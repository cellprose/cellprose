"""Deterministic answers to spreadsheet questions that should not need a language model.

    precedents(m, cell)              the cells a formula reads directly (ranges and names expanded)
    dependents(m, cell, transitive)  the formula cells that read a cell, directly or through other formulas
    impact_static(m, cell)           every cell downstream of a cell in the formula graph (no recalculation)
    impact_exact(m, cell, factor)    the cells whose value actually changes, by recalculating (LibreOffice)
    typed_numbers(m, range)          the cells of a range that hold typed-in numbers rather than formulas
    evaluate_simple(m, formula)      SUM/AVERAGE/MIN/MAX/COUNT of ranges, for numeric checks without Python

All functions take a WorkbookModel (model.load) and return plain Python data.
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from openpyxl.utils import get_column_letter as L
from openpyxl.utils import range_boundaries

from ..reader import MAX_COL, MAX_ROW
from .model import WorkbookModel, addr, is_num, parse_addr

MAX_OPERATION_CELLS = 1_000_000  # explicit calculation and query range budget


def precedents(m: WorkbookModel, cell: str) -> list[str]:
    a = m.norm(cell)
    return sort_cells(m, m.precedents(a))


def dependents(m: WorkbookModel, cell: str, transitive: bool = False) -> list[str]:
    a = m.norm(cell)
    return sort_cells(m, m.dependents(a, transitive))


def impact_static(m: WorkbookModel, cell: str) -> list[str]:
    """Every formula cell downstream of `cell`. A superset of the cells whose value changes: a dependent can keep its
    value (MAX, IF, ROUND, a lookup that does not hit the changed row)."""
    return dependents(m, cell, transitive=True)


def checked_range(body: str, limit: int | None = None) -> tuple[int, int, int, int]:
    c1, r1, c2, r2 = range_boundaries(body.upper())
    if None in (c1, r1, c2, r2) or not (1 <= r1 <= r2 <= MAX_ROW and 1 <= c1 <= c2 <= MAX_COL):
        raise ValueError(f"range {body!r} has invalid worksheet bounds")
    budget = MAX_OPERATION_CELLS if limit is None else limit
    if (c2 - c1 + 1) * (r2 - r1 + 1) > budget:
        raise ValueError(f"range {body!r} exceeds the operation's {budget:,}-cell budget")
    return c1, r1, c2, r2


def expand_range(m: WorkbookModel, rng: str, default_sheet: str | None = None, *, limit: int | None = None) -> list[str]:
    rng = rng.strip().replace("$", "")
    if "!" in rng:
        sh, body = rng.rsplit("!", 1)
        sh = m.resolve_sheet(sh)
    else:
        sh, body = default_sheet or m.sheets[0], rng
    c1, r1, c2, r2 = checked_range(body, limit)
    return [addr(sh, r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]


def typed_numbers(m: WorkbookModel, rng: str) -> list[str]:
    return [a for a in expand_range(m, rng) if m.is_typed_number(a)]


def sort_cells(m: WorkbookModel, cells) -> list[str]:
    def key(a):
        sh, r, c = parse_addr(a)
        return (m.sheets.index(sh) if sh in m.sheets else 0, r, c)
    return sorted(cells, key=key)


def compress(m: WorkbookModel, cells) -> list[str]:
    """Addresses merged into rectangles (column runs first, then equal row spans across adjacent columns)."""
    by_sheet: dict[str, list[tuple[int, int]]] = {}
    for a in cells:
        sh, r, c = parse_addr(a)
        by_sheet.setdefault(sh, []).append((c, r))
    out = []
    for sh in sorted(by_sheet, key=lambda s: m.sheets.index(s) if s in m.sheets else 0):
        runs = []
        for c, r in sorted(by_sheet[sh]):
            if runs and runs[-1][0] == c and runs[-1][2] == r - 1:
                runs[-1] = (c, runs[-1][1], r)
            else:
                runs.append((c, r, r))
        blocks = []
        for c, r1, r2 in sorted(runs, key=lambda x: (x[1], x[2], x[0])):
            if blocks and blocks[-1][2:] == (r1, r2) and blocks[-1][1] == c - 1:
                blocks[-1] = (blocks[-1][0], c, r1, r2)
            else:
                blocks.append((c, c, r1, r2))
        for c1, c2, r1, r2 in sorted(blocks, key=lambda b: (b[2], b[0])):
            a1, a2 = f"{L(c1)}{r1}", f"{L(c2)}{r2}"
            q = f"'{sh}'" if any(ch in sh for ch in " -#&()'+,") else sh
            out.append(f"{q}!{a1}" if a1 == a2 else f"{q}!{a1}:{a2}")
    return out


# ------------------------------------------------------------------ exact impact by recalculation
_BASE: dict[tuple[str, str], dict] = {}


def _all_values(path: Path) -> dict:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    return {f"{ws.title}!{c.coordinate}": c.value for ws in wb.worksheets for row in ws.iter_rows()
            for c in row if c.value is not None}


def _recalc_with(path: Path, edits: dict[str, object] | None, timeout: int = 300) -> dict:
    """Values after an openpyxl save (with `edits` applied) and a LibreOffice recalculation, as the benchmark's impact
    ground truth computes them, so the round trip's own effects cancel against the unedited baseline."""
    import openpyxl
    from ..recalc import recalc_copy
    wb = openpyxl.load_workbook(path)
    for a, v in (edits or {}).items():
        sh, r, c = parse_addr(a)
        wb[sh].cell(row=r, column=c).value = v
    tmp = Path(tempfile.mkdtemp(prefix="cpx-recalc-")) / path.name
    out = None
    try:
        wb.save(tmp)
        out = recalc_copy(tmp, timeout=timeout)
        return _all_values(out)
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)
        if out is not None:
            shutil.rmtree(out.parent, ignore_errors=True)


def _same(a, b) -> bool:
    if is_num(a) and is_num(b):
        return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1)
    return a == b


def impact_exact(m: WorkbookModel, cell: str, factor: float | None = 1.1, value=None, timeout: int = 300) -> list[str]:
    """Cells (other than `cell`) whose recalculated value differs when `cell` is multiplied by `factor` (or set to
    `value`). Needs LibreOffice. The baseline recalculation is cached per file content."""
    a = m.norm(cell)
    old = m.values.get(a)
    if value is None:
        if not is_num(old):
            raise ValueError(f"{a} holds {old!r}, not a number")
        value = old * factor
    key = m.sha256
    if key not in _BASE:
        _BASE[key] = _recalc_with(m.path, None, timeout)
    base = _BASE[key]
    after = _recalc_with(m.path, {a: value}, timeout)
    changed = [k for k in set(base) | set(after) if k != a and not _same(base.get(k), after.get(k))]
    return sort_cells(m, changed)


# ------------------------------------------------------------------ small evaluator
def evaluate_simple(m: WorkbookModel, func: str, rng: str) -> float | int | None:
    """SUM, AVERAGE, MIN, MAX or COUNT of the cached numeric values in a range."""
    vals = [m.values.get(a) for a in expand_range(m, rng)]
    nums = [v for v in vals if is_num(v)]
    f = func.upper()
    if f == "COUNT":
        return len(nums)
    if not nums:
        return None
    return {"SUM": sum(nums), "AVERAGE": sum(nums) / len(nums), "MIN": min(nums), "MAX": max(nums)}[f]
