"""Integrity checks a reviewer runs on a model, done deterministically.

    overrides       a typed number sitting inside (or just after) a run of copy-filled formulas
    inconsistent    a formula whose pattern differs from the same-pattern formulas on both sides of it
    literals        formulas with embedded constants (`=B4*1.05`): an assumption hidden inside a formula
    errors          error values, with their root cells (an error none of whose precedents is an error)
    empty_refs      formulas that read a single empty cell (often a broken link or a deleted input)
    unused_inputs   typed numbers next to formulas that no formula reads
    circular        cycles in the formula graph

`lint(m)` runs them all and returns findings as dicts: kind, cell, detail and severity (high, medium, low).
"""
from __future__ import annotations

import re
from collections import defaultdict

from openpyxl.formula.tokenizer import Tokenizer

from .model import WorkbookModel, addr, is_num, parse_addr

ERROR_VALUES = ("#REF!", "#DIV/0!", "#N/A", "#VALUE!", "#NAME?", "#NUM!", "#NULL!")
TRIVIAL_LITERALS = {0, 1, 2, 3, 4, 10, 12, 100, 1000, 365, 52, 7, 24, 60, -1, 0.5}


def _grid(m: WorkbookModel):
    g = defaultdict(dict)
    for a in m.values:
        sh, r, c = parse_addr(a)
        g[sh][(r, c)] = a
    return g


def _runs(m: WorkbookModel):
    """Maximal runs of numeric cells (typed or formula) along rows and columns: lists of addresses."""
    g = _grid(m)
    for sh, cells in g.items():
        numeric = {p: a for p, a in cells.items() if a in m.formulas or is_num(m.values.get(a))}
        for horizontal in (True, False):
            seen = set()
            for p in sorted(numeric):
                if p in seen:
                    continue
                run = []
                r, c = p
                while (r, c) in numeric:
                    seen.add((r, c))
                    run.append(numeric[(r, c)])
                    r, c = (r, c + 1) if horizontal else (r + 1, c)
                if len(run) >= 3:
                    yield sh, horizontal, run


def overrides(m: WorkbookModel) -> list[dict]:
    out = []
    for sh, horizontal, run in _runs(m):
        pats = [m.r1c1(a) for a in run]
        for i, a in enumerate(run):
            if pats[i] is not None:
                continue
            left = next((pats[j] for j in range(i - 1, -1, -1) if pats[j] is not None), None)
            right = next((pats[j] for j in range(i + 1, len(run)) if pats[j] is not None), None)
            if left is not None and left == right:
                out.append({"kind": "override", "cell": a, "severity": "high",
                            "detail": f"typed {m.values[a]!r} between formulas of one pattern ({left})"})
            elif left is not None and right is None and i >= 3 and len({p for p in pats[max(0, i - 3):i]}) == 1 \
                    and pats[i - 1] is not None:
                out.append({"kind": "override", "cell": a, "severity": "medium",
                            "detail": f"typed {m.values[a]!r} right after a run of formulas ({left})"})
        # a typed number after the first cell of a run whose formulas mostly share one pattern (the first cell of a
        # run, an opening value, often differs by design, so it neither counts nor is flagged)
        rest = [p for p in pats[1:] if p is not None]
        if len(rest) >= 3:
            top = max(set(rest), key=rest.count)
            if rest.count(top) >= 0.6 * len(rest) and rest.count(top) >= 3:
                for i, a in enumerate(run[1:], start=1):
                    if pats[i] is None:
                        out.append({"kind": "override", "cell": a, "severity": "high",
                                    "detail": f"typed {m.values[a]!r} in a run whose formulas share one pattern ({top})"})
    return _dedupe(out)


def inconsistent(m: WorkbookModel, min_run: int = 4, share: float = 0.6) -> list[dict]:
    """A formula whose R1C1 pattern differs from the pattern most formulas in its run (a row or column of formulas,
    at least `min_run` long) share. The first cell of a run is skipped: an opening period often differs by design."""
    out = []
    for sh, horizontal, run in _runs(m):
        cells = [a for a in run if a in m.formulas]
        if len(cells) < min_run:
            continue
        pats = {a: m.r1c1(a) for a in cells}
        counts = defaultdict(int)
        for a in cells[1:]:
            counts[pats[a]] += 1
        top, n = max(counts.items(), key=lambda kv: kv[1])
        if n < share * (len(cells) - 1) or n == len(cells) - 1:
            continue
        for a in cells[1:]:
            if pats[a] != top:
                out.append({"kind": "inconsistent", "cell": a, "severity": "high",
                            "detail": f"={m.formulas[a]} breaks the pattern of its {'row' if horizontal else 'column'} "
                                      f"({n} of {len(cells) - 1} formulas share another one)"})
    return _dedupe(out)


def literals(m: WorkbookModel) -> list[dict]:
    out = []
    for a, f in m.formulas.items():
        try:
            items = Tokenizer("=" + f).items
        except Exception:
            continue
        nums = []
        for t in items:
            if t.type == "OPERAND" and t.subtype == "NUMBER":
                try:
                    v = float(t.value)
                except ValueError:
                    continue
                if v not in TRIVIAL_LITERALS:
                    nums.append(t.value)
        if nums:
            out.append({"kind": "literal", "cell": a, "severity": "low",
                        "detail": f"={f} embeds {', '.join(nums[:4])}"})
    return out


def errors(m: WorkbookModel) -> list[dict]:
    err = {a for a, v in m.values.items() if isinstance(v, str) and v.strip().upper() in ERROR_VALUES}
    out = []
    for a in sorted(err):
        roots = [p for p in m.precedents(a) if p in err]
        if not roots:
            out.append({"kind": "error_root", "cell": a, "severity": "high",
                        "detail": f"{m.values[a]} from ={m.formulas.get(a, '')} (no precedent is an error)",
                        "downstream": len(m.dependents(a, transitive=True) & err)})
    if err:
        out.append({"kind": "error_count", "cell": "", "severity": "low", "detail": f"{len(err)} cells show an error value"})
    return out


def empty_refs(m: WorkbookModel) -> list[dict]:
    out = []
    for a, refs in m.refs.items():
        for ref in refs:
            if ref.size == 1:
                p = addr(ref.sheet, ref.r1, ref.c1)
                if p not in m.values:
                    out.append({"kind": "empty_ref", "cell": a, "severity": "medium",
                                "detail": f"={m.formulas[a]} reads {p}, which is empty"})
    return _dedupe(out)


def unused_inputs(m: WorkbookModel, limit: int = 200) -> list[dict]:
    """Typed numbers in a row or column that also holds formulas, that no formula reads."""
    deps = m.dependents_index
    g = _grid(m)
    out = []
    for sh, cells in g.items():
        rows_with_f = {r for (r, c), a in cells.items() if a in m.formulas}
        cols_with_f = {c for (r, c), a in cells.items() if a in m.formulas}
        for (r, c), a in sorted(cells.items()):
            if a in m.formulas or not is_num(m.values.get(a)) or a in deps:
                continue
            if r in rows_with_f or c in cols_with_f:
                out.append({"kind": "unused_input", "cell": a, "severity": "low",
                            "detail": f"typed {m.values[a]!r} that no formula reads"})
                if len(out) >= limit:
                    return out
    return out


def circular(m: WorkbookModel, limit: int = 20) -> list[dict]:
    """Strongly connected components of size > 1 (or a self-reference), by iterative Tarjan."""
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = [0]
    graph = {a: [p for p in m.precedents(a) if p in m.formulas] for a in m.formulas}
    for root in graph:
        if root in index:
            continue
        work = [(root, iter(graph[root]))]
        index[root] = low[root] = counter[0]
        counter[0] += 1
        stack.append(root)
        on.add(root)
        while work:
            v, it = work[-1]
            nxt = next(it, None)
            if nxt is not None:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter[0]
                    counter[0] += 1
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(graph.get(nxt, ()))))
                elif nxt in on:
                    low[v] = min(low[v], index[nxt])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1 or v in graph.get(v, ()):
                    out.append({"kind": "circular", "cell": comp[0], "severity": "high",
                                "detail": f"cycle of {len(comp)} cells: {', '.join(sorted(comp)[:6])}"})
                    if len(out) >= limit:
                        return out
    return out


def _dedupe(rows):
    seen, out = set(), []
    for r in rows:
        k = (r["kind"], r["cell"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


CHECKS = {"overrides": overrides, "inconsistent": inconsistent, "errors": errors, "empty_refs": empty_refs,
          "circular": circular, "literals": literals, "unused_inputs": unused_inputs}


def lint(m: WorkbookModel, checks=None) -> list[dict]:
    out = []
    for name in checks or CHECKS:
        out += CHECKS[name](m)
    sev = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda f: (sev[f["severity"]], f["kind"], f["cell"]))


def render(findings: list[dict], limit: int = 40) -> str:
    lines = []
    for f in findings[:limit]:
        lines.append(f"- [{f['severity']}] {f['kind']} {f['cell']}: {f['detail']}")
    if len(findings) > limit:
        lines.append(f"- ... {len(findings) - limit} more")
    return "\n".join(lines)
