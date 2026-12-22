"""WorkbookModel: one pass over a workbook that every deterministic operation reuses.

Holds, per cell: the cached value, the formula (if any), its direct precedents (ranges and defined names expanded, whole
rows and columns clipped to the sheet's used range) and an R1C1 pattern, so copy-filled formulas compare equal. The
dependents index is built lazily. Addresses are `Sheet!A1` with the sheet name unquoted.

The model is built from the same openpyxl load the Cellprose writer uses (`cellprose.writer.load_pair`), so what the
engine says about a cell is what the Cellprose text shows for it.
"""
from __future__ import annotations

import hashlib
import itertools
import re
import sys
import time
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.utils import get_column_letter as L
from openpyxl.utils import range_boundaries
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from ..reader import MAX_COL, MAX_ROW
from ..tools import ArrayAreas, RectIndex
from ..writer import is_array_anchor, is_formula_cell, is_table_cell, load_pair

MAX_EXPAND = 50_000          # cells one reference may expand to (as in cellprose.tools)
MAX_INDEX_EDGES = 250_000  # total budget for expanding multi-cell ranges
CELL_RE = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+)$")
VOLATILE = re.compile(r"\b(RAND|RANDBETWEEN|NOW|TODAY|OFFSET|INDIRECT|CELL|INFO)\s*\(", re.I)


def addr(sheet: str, r: int, c: int) -> str:
    return f"{sheet}!{L(c)}{r}"


def parse_addr(a: str) -> tuple[str, int, int]:
    sh, coord = a.rsplit("!", 1)
    col, row = coordinate_from_string(coord.replace("$", ""))
    return sh.strip("'"), row, column_index_from_string(col)


def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


@dataclass
class Ref:
    """One reference inside a formula: a rectangle on a sheet, with which ends are absolute."""
    sheet: str
    c1: int
    r1: int
    c2: int
    r2: int
    text: str                   # as written (after name resolution)
    abs_c1: bool = False
    abs_r1: bool = False
    abs_c2: bool = False
    abs_r2: bool = False
    qualified: bool = False     # written with a sheet name
    via_name: str | None = None

    @property
    def size(self) -> int:
        return (self.c2 - self.c1 + 1) * (self.r2 - self.r1 + 1)

    def cells(self):
        for r in range(self.r1, self.r2 + 1):
            for c in range(self.c1, self.c2 + 1):
                yield addr(self.sheet, r, c)

    def contains(self, sheet: str, r: int, c: int) -> bool:
        return sheet == self.sheet and self.r1 <= r <= self.r2 and self.c1 <= c <= self.c2


@dataclass
class WorkbookModel:
    path: Path
    sheets: list[str]
    values: dict[str, object]                 # every non-empty cell: cached value (formulas) or typed value
    formulas: dict[str, str]                  # formula cells: text without the leading "="
    refs: dict[str, list[Ref]]                # formula cell -> references it reads
    dims: dict[str, tuple[int, int]]          # sheet -> (max_row, max_col)
    names: dict[str, str]                     # defined name (lower) -> target text
    number_formats: dict[str, str] = field(default_factory=dict)
    sheet_state: dict[str, str] = field(default_factory=dict)
    build_seconds: float = 0.0
    sha256: str = ""
    _dependents: dict[str, set[str]] | None = None
    _big_refs: list = field(default_factory=list)
    local_names: dict = field(default_factory=dict)       # sheet -> {name (lower): target}; wins over `names` on that sheet
    # Typed calculation state (audit F02/F03). `values` alone cannot tell "never calculated" from "calculated to empty":
    known_empty: set = field(default_factory=set)         # formula and array cells whose cached result is ""
    errors: dict = field(default_factory=dict)            # cell -> Excel error text ("#DIV/0!") cached or typed there
    array_owners: set = field(default_factory=set)       # array / data-table formula anchors (not in `formulas`)
    # An array formula is written once, in its anchor, and computes every cell of its range:
    array_refs: dict = field(default_factory=dict)        # anchor -> references its formula reads
    array_cells: dict = field(default_factory=dict)       # anchor -> the other cells; for a large array, only those that
    array_members: dict = field(default_factory=dict)     # hold a value or are named by a formula. Those cells -> anchor
    large_arrays: ArrayAreas = field(default_factory=ArrayAreas)   # arrays not listed cell by cell, as rectangles
    _array_readers: dict = field(default_factory=dict)    # anchor of a large array -> formulas reading any cell of it
    _big_index: RectIndex = field(default_factory=RectIndex)     # `_big_refs`, found by position
    _r1c1: dict[str, str] | None = None

    # ------------------------------------------------------------------ basic queries
    def is_formula(self, a: str) -> bool:
        return a in self.formulas or a in self.array_owners or self.array_anchor(a) is not None

    def array_anchor(self, a: str) -> str | None:
        """The anchor of the array formula that computes `a`, when `a` is another cell of its array."""
        hit = self.array_members.get(a)
        if hit is None and self.large_arrays and a not in self.values:
            hit = self.large_arrays.owner(*parse_addr(a))
        return hit

    def unknown(self, a: str) -> str | None:
        """Why the value of `a` cannot be used in a calculation, or None when it is usable (a number, text, a cached
        empty string, or a true blank). "uncached": a formula that was never calculated; "error": a cached Excel error."""
        if a in self.errors:
            return f"holds the Excel error {self.errors[a]}"
        if self.values.get(a) is None and a not in self.known_empty and self.is_formula(a):
            return "is a formula with no cached value"
        return None

    def is_typed_number(self, a: str) -> bool:
        return not self.is_formula(a) and is_num(self.values.get(a))

    def cells_of(self, sheet: str):
        pre = sheet + "!"
        return [a for a in self.values if a.startswith(pre)]

    def resolve_sheet(self, name: str) -> str:
        n = name.strip().strip("'").strip('"').replace("''", "'")
        for s in self.sheets:
            if s == n:
                return s
        for s in self.sheets:
            if s.lower() == n.lower():
                return s
        for s in self.sheets:       # ' Volume Assumptions' is written 'Volume Assumptions' by some tools
            if s.strip().lower() == n.lower():
                return s
        raise KeyError(f"no sheet {name!r}; sheets are {self.sheets}")

    def norm(self, a: str, default_sheet: str | None = None) -> str:
        """Canonical `Sheet!A1` for an address written any common way ('Sheet name'!$B$4, b4, ...)."""
        a = a.strip().replace("$", "")
        if "!" in a:
            sh, coord = a.rsplit("!", 1)
            sh = self.resolve_sheet(sh)
        else:
            sh, coord = default_sheet or self.sheets[0], a
        col, row = coordinate_from_string(coord.upper())
        return f"{sh}!{col}{row}"

    # ------------------------------------------------------------------ graph
    def precedents(self, a: str) -> set[str]:
        """Cells a formula reads. A range of up to MAX_EXPAND cells is expanded; a larger one yields its non-empty
        cells only (found by scanning the sparse model), so the answer never silently drops at a size limit."""
        out = set()
        for ref in self._refs_of(a):
            if ref.size <= MAX_EXPAND:
                out.update(ref.cells())
            else:
                out.update(self._populated_in(ref))
        return out

    def _refs_of(self, a: str):
        """The references that compute `a`: its own formula's, or those of the array formula it belongs to."""
        return self.refs.get(a) or self.array_refs.get(self.array_anchor(a) or a, ())

    def _populated_in(self, ref: Ref) -> list[str]:
        pre = ref.sheet + "!"
        found = []
        for k in self.values:
            if k.startswith(pre):
                _, r, c = parse_addr(k)
                if ref.contains(ref.sheet, r, c):
                    found.append(k)
        return found

    @property
    def dependents_index(self) -> dict[str, set[str]]:
        if self._dependents is None:
            idx: dict[str, set[str]] = defaultdict(set)
            big: list[tuple[Ref, str]] = []
            remaining = MAX_INDEX_EDGES
            rects = RectIndex()
            readers: dict[str, set[str]] = defaultdict(set)
            for f, refs in itertools.chain(self.refs.items(), self.array_refs.items()):
                for ref in refs:
                    if self.large_arrays:
                        for anchor in self.large_arrays.overlapping(ref.sheet, ref.c1, ref.r1, ref.c2, ref.r2):
                            readers[anchor].add(f)
                    size = ref.size
                    # Keep single-cell edges directly indexed even when the range budget is exhausted.
                    if size > 1:
                        if size > min(MAX_EXPAND, remaining):
                            big.append((ref, f))      # kept as a rectangle: found by position, never expanded
                            rects.add(ref.sheet, ref.c1, ref.r1, ref.c2, ref.r2, f)
                            continue
                        remaining -= size
                    for p in ref.cells():
                        idx[p].add(f)
            self._dependents = dict(idx)
            self._big_refs = big
            self._big_index = rects
            self._array_readers = dict(readers)
        return self._dependents

    def _direct_dependents(self, a: str, done: set | None = None) -> set[str]:
        """Formula cells that read `a`; an array formula is given by its anchor alone."""
        out = set(self.dependents_index.get(a, ()))
        if self._big_refs:
            sh, r, c = parse_addr(a)
            out.update(self._big_index.at(sh, r, c, done))
        return out

    def is_read(self, a: str) -> bool:
        """True when some formula reads `a`."""
        return bool(self._direct_dependents(a))

    def dependents(self, a: str, transitive: bool = False) -> set[str]:
        seen: set[str] = set()
        todo, done = [a], set()
        while todo:
            cur = todo.pop()
            hits = self._direct_dependents(cur, done)
            if cur in seen and cur in self._array_readers:      # a large array was reached: whatever reads any of it
                hits |= self._array_readers[cur]
            for d in hits:
                if d not in seen:
                    reached = [d, *self.array_cells.get(d, ())]
                    seen.update(reached)
                    if transitive:
                        todo.extend(reached)
        seen.discard(a)
        return seen

    def typed_inputs(self, a: str) -> set[str]:
        """Every typed number `a` depends on, directly or through other formulas. There is no size limit: each non-empty
        cell is visited once, however many overlapping ranges read it."""
        columns: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
        for p in itertools.chain(self.values, (p for p in self.array_members if p not in self.values)):
            sh, r, c = parse_addr(p)
            columns[sh][c].append(r)
        used_columns = {}
        for sh, cols in columns.items():
            used_columns[sh] = sorted(cols)
            for rows in cols.values():
                rows.sort()
        # open_columns[sheet][i] leads in the same way to the first column that still has unvisited rows
        open_columns = {sh: list(range(len(cols) + 1)) for sh, cols in used_columns.items()}
        # after[(sheet, column)][i] leads to the first unvisited row at or below position i of that column
        after: dict[tuple[str, int], list[int]] = {}

        def unvisited(jump: list[int], i: int) -> int:
            while jump[i] != i:
                jump[i] = jump[jump[i]]
                i = jump[i]
            return i

        out: set[str] = set()
        start = self.array_anchor(a) or a
        followed, todo = {start}, [start]
        while todo:
            cur = todo.pop()
            for ref in self.refs.get(cur) or self.array_refs.get(cur, ()):
                if self.large_arrays:                 # their blank cells are not in `columns`
                    new = self.large_arrays.overlapping(ref.sheet, ref.c1, ref.r1, ref.c2, ref.r2) - followed
                    followed |= new
                    todo.extend(new)
                cols, k = used_columns.get(ref.sheet, []), bisect_left(used_columns.get(ref.sheet, []), ref.c1) - 1
                while cols:
                    k = unvisited(open_columns[ref.sheet], k + 1)
                    if k >= len(cols) or cols[k] > ref.c2:
                        break
                    c = cols[k]
                    rows = columns[ref.sheet][c]
                    jump = after.get((ref.sheet, c))
                    if jump is None:
                        jump = after[ref.sheet, c] = list(range(len(rows) + 1))
                    i = unvisited(jump, bisect_left(rows, ref.r1))
                    while i < len(rows) and rows[i] <= ref.r2:
                        jump[i] = i + 1
                        p = addr(ref.sheet, rows[i], c)
                        if self.is_formula(p):
                            p = self.array_anchor(p) or p
                            if p not in followed:
                                followed.add(p)
                                todo.append(p)
                        elif is_num(self.values[p]):
                            out.add(p)
                        i = unvisited(jump, i)
                    if unvisited(jump, 0) == len(rows):
                        open_columns[ref.sheet][k] = k + 1
        return out

    def transitive_precedents(self, a: str, limit: int = 100_000) -> set[str]:
        """Cells `a` reads, directly or not, blank ones included. The walk stops at about `limit` cells, so the result
        can be partial; use `typed_inputs` for a complete list of inputs."""
        seen: set[str] = set()
        read: set[str] = set()                    # formulas already followed: the cells of an array share one
        todo = [a]
        while todo and len(seen) < limit:
            cur = todo.pop()
            cur = self.array_anchor(cur) or cur
            if cur in read:
                continue
            read.add(cur)
            if self.large_arrays:
                for ref in self._refs_of(cur):
                    todo.extend(self.large_arrays.overlapping(ref.sheet, ref.c1, ref.r1, ref.c2, ref.r2))
            for p in self.precedents(cur):
                if p not in seen:
                    seen.add(p)
                    if self.is_formula(p):
                        todo.append(p)
        seen.discard(a)
        return seen

    # ------------------------------------------------------------------ R1C1 patterns
    def r1c1(self, a: str) -> str | None:
        """The formula at `a` with relative references written as offsets, so a copy-filled block shares one pattern."""
        if self._r1c1 is None:
            self._r1c1 = {}
        if a in self._r1c1:
            return self._r1c1[a]
        f = self.formulas.get(a)
        if f is None:
            return None
        sh, r0, c0 = parse_addr(a)
        out = []
        try:
            items = Tokenizer("=" + f).items
        except Exception:
            self._r1c1[a] = f
            return f
        for t in items:
            if t.type == "OPERAND" and t.subtype == "RANGE":
                out.append(_r1c1_ref(t.value, r0, c0))
            else:
                out.append(t.value)
        pat = "".join(out)
        self._r1c1[a] = pat
        return pat

    # ------------------------------------------------------------------ summary
    def stats(self) -> dict:
        return {"sheets": len(self.sheets), "cells": len(self.values), "formulas": len(self.formulas),
                "typed_numbers": sum(1 for a in self.values if self.is_typed_number(a)),
                "build_seconds": round(self.build_seconds, 3)}


_PART = re.compile(r"^(\$?)([A-Z]{1,3})?(\$?)(\d+)?$")


def _r1c1_ref(text: str, r0: int, c0: int) -> str:
    """`B4` in C5 -> `R[-1]C[-1]`; `$B$4` -> `R4C2`; names and anything unparsed are kept as written."""
    sheet = ""
    body = text
    if "!" in text:
        sheet, body = text.rsplit("!", 1)
        sheet += "!"
    parts = body.split(":")
    conv = []
    for p in parts:
        m = _PART.match(p.upper())
        if not m or (m.group(2) is None and m.group(4) is None):
            return text
        ca, col, ra, row = m.groups()
        s = ""
        if row is not None:
            s += f"R{row}" if ra else f"R[{int(row) - r0}]"
        if col is not None:
            ci = column_index_from_string(col)
            s += f"C{ci}" if ca else f"C[{ci - c0}]"
        conv.append(s)
    return sheet + ":".join(conv)


def _parse_range(text: str, host_sheet: str, model_dims: dict, sheets: list[str]) -> Ref | None:
    """A reference token (no defined names) -> Ref, or None for external, structured or unparsable references."""
    t = text.strip()
    if "[" in t or "#REF" in t.upper():
        return None                                   # another workbook, a structured reference or a broken one
    qualified = "!" in t
    if qualified:
        sh, rng = t.rsplit("!", 1)
        sh = sh.strip()
        if sh.startswith("'") and sh.endswith("'"):
            sh = sh[1:-1].replace("''", "'")
        if ":" in sh:                                 # 3D reference Sheet1:Sheet3!A1
            return None
        match = next((s for s in sheets if s == sh), None) or next((s for s in sheets if s.lower() == sh.lower()), None)
        if match is None:
            return None
        sh = match
    else:
        sh, rng = host_sheet, t
    rng = rng.strip()
    try:
        c1, r1, c2, r2 = range_boundaries(rng.replace("$", ""))
    except Exception:
        return None
    max_r, max_c = model_dims.get(sh, (1, 1))
    c1, r1 = c1 or 1, r1 or 1
    c2 = c2 if c2 is not None else max_c
    r2 = r2 if r2 is not None else max_r
    if not (1 <= r1 <= max(r1, r2) <= MAX_ROW and 1 <= c1 <= max(c1, c2) <= MAX_COL):
        return None
    ends = rng.split(":")
    a1 = ends[0]
    a2 = ends[-1]
    return Ref(sh, c1, r1, max(c1, c2), max(r1, r2), text, abs_c1=a1.startswith("$"),
               abs_r1="$" in a1.lstrip("$"), abs_c2=a2.startswith("$"), abs_r2="$" in a2.lstrip("$"),
               qualified=qualified)


def _formula_refs(formula: str, host_sheet: str, names: dict, dims: dict, sheets: list[str], local: dict | None = None) -> list[Ref]:
    out = []
    try:
        items = Tokenizer("=" + formula).items
    except Exception:
        return out
    for t in items:
        if t.type != "OPERAND" or t.subtype != "RANGE":
            continue
        v = t.value
        via = None
        target = (local or {}).get(v.lower()) or names.get(v.lower())
        if target is not None:
            via, v = t.value, target.lstrip("=")
        for part in v.split(","):
            ref = _parse_range(part, host_sheet, dims, sheets)
            if ref is not None:
                ref.via_name = via
                out.append(ref)
    return out


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _map_arrays(m: WorkbookModel, areas: dict[str, tuple[int, int, int, int]]) -> None:
    """Record which array formula computes each cell. Arrays are listed cell by cell while the budget lasts. The others
    are kept as rectangles, and only their cells that hold a value or are named by a formula are listed."""
    def claim(p: str, anchor: str | None) -> None:
        if anchor and p != anchor and p not in m.array_members and p not in m.formulas and p not in m.array_owners:
            m.array_members[p] = anchor
            m.array_cells[anchor].append(p)
    remaining = MAX_INDEX_EDGES
    for a, (c1, r1, c2, r2) in areas.items():
        sh, size = a.rsplit("!", 1)[0], (c2 - c1 + 1) * (r2 - r1 + 1)
        m.array_cells[a] = []
        if size > min(MAX_EXPAND, remaining):
            m.large_arrays.add(sh, c1, r1, c2, r2, a)
            continue
        remaining -= size
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                claim(addr(sh, r, c), a)
    if m.large_arrays:
        named = (addr(ref.sheet, ref.r1, ref.c1) for refs in itertools.chain(m.refs.values(), m.array_refs.values())
                 for ref in refs if ref.size == 1)
        for p in itertools.chain(m.values, m.known_empty, named):
            claim(p, m.large_arrays.owner(*parse_addr(p)))


def load(path: str | Path) -> WorkbookModel:
    """Build the model of an .xlsx file (one openpyxl load of formulas and one of cached values)."""
    t0 = time.perf_counter()
    path = Path(path)
    fwb, vwb = load_pair(path)
    sheets = [ws.title for ws in fwb.worksheets]
    names = {n.lower(): d.attr_text for n, d in fwb.defined_names.items() if d.attr_text}
    local_names = {}
    for ws in fwb.worksheets:                                 # a sheet-scoped name is visible only on its own sheet, and wins there
        local_names[ws.title] = {n.lower(): d.attr_text for n, d in ws.defined_names.items() if d.attr_text}
    values, formulas, fmts, dims, state = {}, {}, {}, {}, {}
    errors, owners, arrays = {}, set(), {}
    known_empty = {f"{sh}!{co}" for sh, co in getattr(vwb, "_cellprose_empty", ())}
    for fws in fwb.worksheets:
        vws = vwb[fws.title]
        dims[fws.title] = (fws.max_row, fws.max_column)
        state[fws.title] = fws.sheet_state
        for row in fws.iter_rows():
            for c in row:
                if c.value is None:
                    continue
                a = f"{fws.title}!{c.coordinate}"
                if c.value == "":
                    known_empty.add(a)                        # stored empty text: a result if an array computes the cell
                    continue
                if is_formula_cell(c):
                    formulas[a] = c.value[1:]
                    values[a] = vws[c.coordinate].value
                elif is_array_anchor(c) or is_table_cell(c):
                    values[a] = vws[c.coordinate].value
                    owners.add(a)
                    if is_array_anchor(c):
                        arrays[a] = ((c.value.text or "").removeprefix("="), c.value.ref or c.coordinate)
                else:
                    values[a] = c.value
                if a in known_empty and values[a] is None:
                    values[a] = ""                        # a calculated empty string, distinct from "never calculated"
                if vws[c.coordinate].data_type == "e" and values[a] is not None:
                    errors[a] = values[a]
                if c.number_format and c.number_format != "General":
                    fmts[a] = c.number_format
    areas = {a: range_boundaries(rng) for a, (_, rng) in arrays.items()}
    for a, (_, _, c2, r2) in areas.items():                   # a never-calculated array cell can be missing from the file
        sh = a.rsplit("!", 1)[0]
        dims[sh] = (max(dims[sh][0], r2), max(dims[sh][1], c2))
    refs = {}
    for a, f in formulas.items():
        host = a.rsplit("!", 1)[0]
        refs[a] = _formula_refs(f, host, names, dims, sheets, local_names.get(host))
    m = WorkbookModel(path=path, sheets=sheets, values=values, formulas=formulas, refs=refs, dims=dims, names=names,
                      number_formats=fmts, sheet_state=state, local_names=local_names,
                      errors=errors, array_owners=owners)
    for a, (f, _) in arrays.items():
        host = a.rsplit("!", 1)[0]
        m.array_refs[a] = _formula_refs(f, host, names, dims, sheets, local_names.get(host))
    m.known_empty = known_empty
    _map_arrays(m, areas)
    m.known_empty = {a for a in known_empty if m.is_formula(a)}
    for a in m.known_empty:
        m.values.setdefault(a, "")                            # an array's empty text is a value too, not an empty cell
    m.sha256 = file_sha256(path)
    m.build_seconds = time.perf_counter() - t0
    return m
