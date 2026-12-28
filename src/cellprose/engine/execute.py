"""The engine side of plan-and-execute: run one operation a model wrote, exactly, on the whole workbook.

An operation is a small JSON object. The model chooses it; this module computes it, so arithmetic, counting, graph
walks and recalculation are exact however small the model is.

  {"answer": X}                                   the model's own answer, passed through
  {"op": "value", "cell": "S!B5"}                 cached value of a cell
  {"op": "calc", "expr": "(S!H9/S!D9)^(1/4)-1"}   Excel-style arithmetic over cells and ranges: + - * / ^,
                                                  SUM AVERAGE MIN MAX COUNT MEDIAN STDEV ABS ROUND SQRT POWER LN EXP
  {"op": "query", "table": "S" | "S!A1:J3001", "where": [["Status", "=", "Paid"], ...],
   "agg": "sum|count|average|median|min|max|stdev|first|address|cells",
   "column": "Amount", "group_by": "Product", "pick": "max|min"}
                                                  filter the rows of a table (its first row holds the headers) and
                                                  aggregate one column; with group_by and pick, the group label
                                                  whose aggregate is largest or smallest
  {"op": "precedents", "cell": X}                 the cells its formula reads directly
  {"op": "inputs", "cell": X, "sheet": "S"}       typed-in numbers it depends on, directly or not (optionally on S)
  {"op": "dependents", "cell": X, "transitive": true}
  {"op": "typed", "range": "S!B2:F9"}             cells of a range holding typed-in numbers
  {"op": "whatif", "set": {"S!B5": 0.09}, "read": "S!C12"}     value after recalculating (LibreOffice)
  {"op": "whatif", "set": {...}, "changed": true}               every other cell whose value changes
  {"op": "audit", "sheet": "S", "check": "override|inconsistent|literal|error|empty_ref"}
                                                  cells the deterministic lint flags on that sheet

`run(m, op)` returns (result, error). Errors are short sentences meant to be shown to the model in a repair round.
"""
from __future__ import annotations

import ast
import math
import re
import statistics


from . import engine, lint
from .model import WorkbookModel, addr, is_num, parse_addr


class OpError(Exception):
    pass


def _ref_regex(m: WorkbookModel):
    names = sorted(m.sheets, key=len, reverse=True)
    alts = []
    for n in names:
        alts += ["'" + re.escape(n.replace("'", "''")) + "'", "'" + re.escape(n.strip().replace("'", "''")) + "'",
                 re.escape(n.strip())]
    return re.compile(r"(?<![A-Za-z0-9_])((?:" + "|".join(alts) + r")!\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)")


def _cells(m: WorkbookModel, ref: str, limit: int) -> list[str]:
    ref = ref.strip()
    if ":" in ref.split("!")[-1]:
        return engine.expand_range(m, ref, limit=limit)
    if limit < 1:
        raise OpError("calculation exceeds its cell budget")
    return [m.norm(ref)]


def _num(v):
    if is_num(v):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------------------------- calc
def _flat(args):
    out = []
    for a in args:
        if isinstance(a, list):
            out += [x for x in a if isinstance(x, (int, float)) and not isinstance(x, bool)]
        elif isinstance(a, (int, float)) and not isinstance(a, bool):
            out.append(a)
    return out


def _safe_pow(a, b):
    """`a ** b` with a bound on the size of an integer result, so `9^9^9^9` cannot hang or exhaust memory."""
    if isinstance(a, int) and isinstance(b, int) and b > 0 and abs(a) > 1 and b * abs(a).bit_length() > 4096:
        raise OpError("the power is too large to compute")
    return a ** b


def _round(x, n=0):
    """ROUND with a bounded digits argument: Python's round() takes seconds on ROUND(5,-10^9)."""
    n = int(n)
    if n > 400:             # more digits than a float or any realistic integer can hold: nothing to round
        return x
    if n < -400:
        return 0
    return round(x, n)


FUNCS = {
    "SUM": lambda *a: sum(_flat(a)),
    "AVERAGE": lambda *a: statistics.fmean(_flat(a)),
    "MIN": lambda *a: min(_flat(a)),
    "MAX": lambda *a: max(_flat(a)),
    "COUNT": lambda *a: len(_flat(a)),
    "MEDIAN": lambda *a: statistics.median(_flat(a)),
    "STDEV": lambda *a: statistics.stdev(_flat(a)),
    "ABS": lambda x: abs(x),
    "ROUND": lambda x, n=0: _round(x, n),
    "SQRT": lambda x: math.sqrt(x),
    "POWER": lambda x, y: _safe_pow(x, y),
    "LN": lambda x: math.log(x),
    "EXP": lambda x: math.exp(x),
    "PRODUCT": lambda *a: math.prod(_flat(a)),
}
_ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load, ast.Call, ast.Add, ast.Sub,
            ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd, ast.Mod)


class _Pow(ast.NodeTransformer):
    def visit_BinOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Pow):
            return ast.copy_location(ast.Call(ast.Name("__pow", ast.Load()), [node.left, node.right], []), node)
        return node


def _require_known(m: WorkbookModel, cells, what: str = "the result") -> None:
    """A cell that is a never-calculated formula, an array owner without a cache, or a cached Excel error is an unknown,
    not a blank or a zero: a total, count, filter or grouping over it would be silently wrong. Calculated empty strings,
    numeric zero and true blanks are known and pass."""
    bad = [(c, m.unknown(c)) for c in cells]
    bad = [(c, why) for c, why in bad if why]
    if bad:
        more = f" and {len(bad) - 3} more" if len(bad) > 3 else ""
        shown = ", ".join(f"{c} {why}" for c, why in bad[:3])
        raise OpError(f"{shown}{more}, so {what} would be incomplete; recalculate the workbook (LibreOffice) or open "
                      "and save it in Excel first, or fix the error")


def calc(m: WorkbookModel, expr: str, used: set | None = None):
    e = expr.strip().lstrip("=")
    env = {}
    remaining = engine.MAX_OPERATION_CELLS

    def sub(mm):
        nonlocal remaining
        ref = mm.group(1)
        k = f"__r{len(env)}"
        cells = _cells(m, ref, remaining)
        remaining -= len(cells)
        _require_known(m, cells)
        if len(cells) == 1 and ":" not in ref.split("!")[-1]:
            v = m.values.get(cells[0])
            n = _num(v)
            if n is None:
                raise OpError(f"{cells[0]} holds {v!r}, not a number")
            env[k] = n
            if used is not None:
                used.add(cells[0])
        else:
            numbers = []
            for cell in cells:
                n = _num(m.values.get(cell))
                if n is not None:
                    numbers.append(n)
                    if used is not None:
                        used.add(cell)
            env[k] = numbers
        return k
    e = _ref_regex(m).sub(sub, e)
    e = e.replace("^", "**")
    e = re.sub(r"\b([A-Za-z]+)\s*\(", lambda mm: mm.group(1).upper() + "(", e)
    try:
        tree = ast.parse(e, mode="eval")
    except SyntaxError as ex:
        raise OpError(f"cannot parse expression: {ex.msg}")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise OpError(f"unsupported syntax in expression: {type(node).__name__}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise OpError("only numbers are allowed in an expression")  # "a"*10**9 would exhaust memory
        if isinstance(node, ast.Name) and node.id not in env and node.id not in FUNCS:
            raise OpError(f"unknown name {node.id!r} (qualify cell references with the sheet name, e.g. Sheet1!B5)")
    try:
        tree = ast.fix_missing_locations(_Pow().visit(tree))
        return eval(compile(tree, "<calc>", "eval"), {"__builtins__": {}, "__pow": _safe_pow, **FUNCS}, env)   # noqa: S307 (AST checked)
    except ZeroDivisionError:
        raise OpError("division by zero")
    except (ValueError, TypeError, OverflowError, statistics.StatisticsError) as ex:
        raise OpError(f"cannot evaluate: {ex}")


# ---------------------------------------------------------------------------------------------- query
def _table(m: WorkbookModel, table: str):
    """(sheet, header row, first col, last row, last col) of a table given as a sheet name or a range."""
    t = table.strip()
    if "!" in t:
        sh, body = t.replace("$", "").rsplit("!", 1)
        sh = m.resolve_sheet(sh)
        c1, r1, c2, r2 = engine.checked_range(body)
        return sh, r1, c1, r2, c2
    sh = m.resolve_sheet(t)
    hi_r, hi_c = m.dims.get(sh, (1, 1))
    return sh, 1, 1, hi_r, hi_c


def _match(v, op, x) -> bool:
    if hasattr(v, "isoformat"):
        v = v.isoformat()[:10]
    nv, nx = _num(v), _num(x)
    if op in (">", ">=", "<", "<=") or (nv is not None and nx is not None):
        if nv is None or nx is None:
            sv, sx = str(v), str(x)
            return {">": sv > sx, ">=": sv >= sx, "<": sv < sx, "<=": sv <= sx}.get(op, False)
        return {"=": nv == nx, "==": nv == nx, "!=": nv != nx, "<>": nv != nx, ">": nv > nx, ">=": nv >= nx,
                "<": nv < nx, "<=": nv <= nx}.get(op, False)
    sv, sx = str(v if v is not None else "").strip().lower(), str(x).strip().lower()
    if op in ("=", "=="):
        return sv == sx
    if op in ("!=", "<>"):
        return sv != sx
    if op == "contains":
        return sx in sv
    if op == "startswith":
        return sv.startswith(sx)
    raise OpError(f"unknown operator {op!r}")


def query(m: WorkbookModel, table: str, where=None, agg="sum", column=None, group_by=None, pick=None, used: set | None = None):
    sh, hr, c1, r2, c2 = _table(m, table)
    used = set() if used is None else used
    heads = {}
    for c in range(c1, c2 + 1):
        v = m.values.get(addr(sh, hr, c))
        if isinstance(v, str):
            heads[" ".join(v.split()).lower()] = c
    used.update(addr(sh, hr, c) for c in heads.values())
    if not heads:
        raise OpError(f"no header row at {sh}!{hr}; give the table as a range whose first row holds the headers")

    def col(name):
        k = " ".join(str(name).split()).lower()
        if k in heads:
            return heads[k]
        cands = [c for h, c in heads.items() if k in h or h in k]
        if len(cands) == 1:
            return cands[0]
        raise OpError(f"no column {name!r}; columns are {list(heads)}")
    conds = [(col(w[0]), w[1], w[2]) for w in (where or [])]
    rows, unsure = [], []
    for r in range(hr + 1, r2 + 1):
        pending, excluded = [], False       # an unknown cell matters only if no other condition excludes the row
        for c, op, x in conds:
            a = addr(sh, r, c)
            used.add(a)
            if m.unknown(a):
                pending.append(a)
            elif not _match(m.values.get(a), op, x):
                excluded = True
                break
        if not excluded:
            rows.append(r)
            unsure += pending
    _require_known(m, unsure, "the set of matching rows")
    agg = (agg or "sum").lower()
    cc = col(column) if column else None

    def aggregate(rs):
        if cc is not None:
            used.update(addr(sh, r, cc) for r in rs)
        if agg == "count":
            return len(rs)
        if cc is None:
            raise OpError(f"agg {agg!r} needs a column")
        if agg in ("first", "value"):
            if not rs:
                raise OpError("no row matches")
            _require_known(m, [addr(sh, rs[0], cc)], "the value")
            return m.values.get(addr(sh, rs[0], cc))
        if agg == "address":
            if not rs:
                raise OpError("no row matches")
            return addr(sh, rs[0], cc)
        if agg == "cells":
            return [addr(sh, r, cc) for r in rs]
        _require_known(m, [addr(sh, r, cc) for r in rs])
        vals = [n for n in (_num(m.values.get(addr(sh, r, cc))) for r in rs) if n is not None]
        if not vals:
            raise OpError("no numeric values in the matching rows")
        return {"sum": sum, "average": statistics.fmean, "mean": statistics.fmean, "median": statistics.median,
                "min": min, "max": max, "stdev": statistics.stdev}[agg](vals)
    if group_by:
        gc = col(group_by)
        groups: dict = {}
        _require_known(m, [addr(sh, r, gc) for r in rows], "the groups")
        used.update(addr(sh, r, gc) for r in rows)
        for r in rows:
            groups.setdefault(m.values.get(addr(sh, r, gc)), []).append(r)
        res = {k: aggregate(v) for k, v in groups.items()}
        if pick in ("max", "min"):
            if not res:
                raise OpError("no row matches")
            return (max if pick == "max" else min)(res, key=res.get)
        return {str(k): v for k, v in res.items()}
    return aggregate(rows)


# ---------------------------------------------------------------------------------------------- graph and recalc
def audit(m: WorkbookModel, sheet: str | None, check: str):
    name = {"override": "overrides", "overrides": "overrides", "inconsistent": "inconsistent", "literal": "literals",
            "literals": "literals", "error": "errors", "errors": "errors", "empty_ref": "empty_refs"}.get(check)
    if name is None:
        raise OpError(f"unknown check {check!r}")
    sh = m.resolve_sheet(sheet) if sheet else None
    found = [f["cell"] for f in lint.CHECKS[name](m) if f["cell"] and (sh is None or f["cell"].startswith(sh + "!"))]
    return engine.sort_cells(m, found)


def whatif(m: WorkbookModel, set_: dict, read=None, changed=False):
    edits = {}
    for k, v in (set_ or {}).items():
        a = m.norm(k)
        if m.is_formula(a):
            raise OpError(f"{a} holds a formula; set an input cell")
        edits[a] = v
    if not edits:
        raise OpError("whatif needs set: {cell: value}")
    after = engine._recalc_with(m.path, edits)
    if changed:
        key = m.sha256
        if key not in engine._BASE:
            engine._BASE[key] = engine._recalc_with(m.path, None)
        base = engine._BASE[key]
        diff = [k for k in set(base) | set(after) if k not in edits and not engine._same(base.get(k), after.get(k))]
        return engine.sort_cells(m, diff)
    if read is None:
        raise OpError("whatif needs read (a cell) or changed: true")
    if isinstance(read, list):
        return [after.get(m.norm(r)) for r in read]
    return after.get(m.norm(read))


def is_direct(op) -> bool:
    """True for a bare answer the model wrote itself, not an operation the engine can run on the workbook."""
    return not isinstance(op, dict) or ("answer" in op and "op" not in op)


def run(m: WorkbookModel, op: dict, used: set | None = None):
    """(result, None) or (None, error message). If `used` is given, the workbook cells the operation actually read
    are added to it: an empty set after a successful run means the result came from literals, not from the workbook."""
    used = set() if used is None else used
    try:
        if not isinstance(op, dict):
            return op, None                         # a bare answer
        if "answer" in op and "op" not in op:
            return op["answer"], None
        kind = str(op.get("op", "")).lower()
        if kind == "value":
            a = m.norm(op["cell"])
            if m.unknown(a):
                raise OpError(f"{a} {m.unknown(a)}, so it has no value to report")
            if a not in m.values:
                raise OpError(f"{a} is empty")
            used.add(a)
            v = m.values[a]
            return (v.isoformat()[:10] if hasattr(v, "isoformat") else v), None
        if kind == "calc":
            return calc(m, str(op["expr"]), used), None
        if kind == "query":
            return query(m, op["table"], op.get("where"), op.get("agg", "sum"), op.get("column"), op.get("group_by"),
                         op.get("pick"), used), None
        if kind in ("precedents", "dependents", "inputs") and op.get("cell"):
            used.add(m.norm(op["cell"]))
        if kind == "typed" and op.get("range"):
            used.update(engine.expand_range(m, op["range"]))
        if kind == "whatif":
            used.update(m.norm(k) for k in (op.get("set") or {}))
            r = op.get("read")
            used.update(m.norm(x) for x in (r if isinstance(r, list) else [r] if r else []))
        if kind == "precedents":
            return engine.precedents(m, op["cell"]), None
        if kind == "inputs":
            a = m.norm(op["cell"])
            sh = m.resolve_sheet(op["sheet"]) if op.get("sheet") else None
            ins = [p for p in m.typed_inputs(a) if sh is None or p.startswith(sh + "!")]
            return engine.sort_cells(m, ins), None
        if kind == "dependents":
            return engine.dependents(m, op["cell"], bool(op.get("transitive", True))), None
        if kind == "typed":
            return engine.typed_numbers(m, op["range"]), None
        if kind == "whatif":
            return whatif(m, op.get("set"), op.get("read"), bool(op.get("changed"))), None
        if kind == "audit":
            result = audit(m, op.get("sheet"), str(op.get("check", "")))
            used.update(result)
            return result, None
        if kind == "need":
            return None, "need"
        raise OpError(f"unknown op {kind!r}")
    except OpError as e:
        return None, str(e)
    except KeyError as e:
        return None, f"missing or unknown name: {e}"
    except Exception as e:      # noqa: BLE001 - every failure goes back to the model as text
        return None, f"{type(e).__name__}: {e}"
