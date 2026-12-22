"""Targeted reads of a workbook for agents: outline, read_range, find and trace (experiments/E33).

Each returns plain text in Cellprose notation, so an agent can map a large workbook first and then read only the cells
a question needs, instead of loading the whole file or writing openpyxl code. The MCP server and the benchmark's
`agent_cellprose_tools` arm call these same functions.

    outline(path)                      index of every region + the compact profile (long regions elided)
    read_range(path, "Sheet!A1:F40")   that rectangle as Cellprose (values, formulas, formats)
    find(path, "Net Income")           cells whose text contains the words, with the values to their right
    trace(path, "Sheet!E12")           a formula's direct precedents, or (dependents=True) every cell that reads it
    index(path)                        the region map only (headings, sizes, header rows), no values
    read_ranges(path, [refs])          several rectangles in one call, formats blocks left out by default
    whatif(path, "Sheet!B3", factor=1.1)  set one cell, recalculate with LibreOffice, list the cells whose value changes

The lean agent of experiments/E34 uses index, read_ranges, find, trace(compact=True) and whatif.
"""
from __future__ import annotations

import shutil
from collections import defaultdict
from pathlib import Path

from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.utils import get_column_letter as L
from openpyxl.utils import range_boundaries

from .reader import MAX_COL, MAX_ROW
from .writer import Options, detect_regions, dumps_workbook, fmt_value, is_array_anchor, is_formula_cell, load_pair, quote_sheet

OUTLINE_ROWS = 6          # rows kept per region in the outline (head + tail), before the rest is elided
MAX_HITS = 30
MAX_EXPAND = 50_000       # cells a single range reference may expand to when tracing (whole-column refs are clipped)
MAX_INDEX_EDGES = 250_000  # total budget for expanding multi-cell ranges


_PAIRS: dict = {}      # content digest -> (fwb, vwb); at most 4, oldest dropped


def _digest(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def _extent(ws) -> tuple[int, int]:
    """(last row, last column) in use, counting the whole range of an array formula: its last cells can be missing from
    the file when they were never calculated."""
    rows, cols = ws.max_row, ws.max_column
    for cell in list(ws._cells.values()):
        if is_array_anchor(cell) and cell.value.ref:
            _, _, c2, r2 = range_boundaries(cell.value.ref)
            rows, cols = max(rows, r2), max(cols, c2)
    return rows, cols


def _pair(name: str, digest: str, data: bytes):
    """The workbook pair for these exact bytes, from a private copy of them (so what is parsed is what was hashed).
    The key is the content digest alone: equal bytes give equal workbooks, whatever the path or mtime."""
    hit = _PAIRS.get(digest)
    if hit is None:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="cellprose-pair-") as d:
            snap = Path(d) / name
            snap.write_bytes(data)
            fwb, vwb = load_pair(snap)
        # Sheet sizes as loaded. openpyxl grows max_row/max_column when a cell is merely looked up, so reads must not
        # decide how far an open-ended reference reaches (audit F05).
        fwb._cellprose_dims = {ws.title: _extent(ws) for ws in fwb.worksheets}
        fwb._cellprose_digest = digest
        if len(_PAIRS) >= 4:
            _PAIRS.pop(next(iter(_PAIRS)))
        hit = _PAIRS[digest] = (fwb, vwb)
    return hit


def _load(path):
    p = Path(path)
    data = p.read_bytes()
    return _pair(p.name, _digest(data), data)


def _title(name: str) -> str:
    """The sheet title a written name stands for: `'O''Brien'` (Excel) or `"A#1"` (Cellprose) without its quotes."""
    name = name.strip()
    if len(name) > 1 and name[0] == name[-1] == '"':
        return name[1:-1]
    if len(name) > 1 and name[0] == name[-1] == "'":
        return name[1:-1].replace("''", "'")
    return name.strip("'")


def _sheet(fwb, name: str):
    name = _title(name)
    for ws in fwb.worksheets:
        if ws.title == name or ws.title.lower() == name.lower():
            return ws
    raise ValueError(f"no sheet {name!r}; sheets are {fwb.sheetnames}")


def split_ref(ref: str, fwb, default: str | None = None) -> tuple[str, str]:
    ref = ref.replace("$", "").strip()
    if "!" in ref:
        sh, rng = ref.rsplit("!", 1)
    else:
        sh, rng = default or fwb.worksheets[0].title, ref
    return _sheet(fwb, sh).title, rng.upper()


def _shown(fws, vws, r, c) -> str:
    fc, vc = fws.cell(row=r, column=c), vws.cell(row=r, column=c)
    if is_formula_cell(fc) or is_array_anchor(fc) or (
            fc.value in (None, "") and _arrays(fws.parent).anchor(f"{quote_sheet(fws.title)}!{fc.coordinate}")):
        return _result(vws.parent, fws.title, fc.coordinate, vc.value)
    return fmt_value(fc.value)


def _result(vwb, sheet: str, coord: str, v) -> str:
    """A formula's cached result as shown: `""` for the empty string, `?` when there is none."""
    if v == "" or (v is None and (sheet, coord) in getattr(vwb, "_cellprose_empty", ())):
        return '""'
    return "?" if v is None else fmt_value(v, computed=True)


# ------------------------------------------------------------------ outline

def index_lines(fwb, vwb, max_rows: int = OUTLINE_ROWS) -> list[str]:
    """Per sheet: used range, region and formula counts. Then each region longer than `max_rows` rows (the ones the
    outline elides): `Sheet!A1:F900 rows=900 formulas=12 | first row: Date|Units|Price`."""
    out = []
    for fws in fwb.worksheets:
        vws = vwb[fws.title]
        regions, loose = detect_regions(fws)
        nf = sum(1 for row in fws.iter_rows() for c in row if is_formula_cell(c))
        out.append(f"{quote_sheet(fws.title)}: used {fws.dimensions}, {len(regions)} regions, {len(loose)} loose cells, "
                   f"{nf} formulas")
        for (r1, c1, r2, c2) in regions:
            if r2 - r1 + 1 <= max_rows:
                continue
            n = sum(1 for r in range(r1, r2 + 1) for c in range(c1, c2 + 1) if is_formula_cell(fws.cell(row=r, column=c)))
            first = [x for x in (_shown(fws, vws, r1, c) for c in range(c1, c2 + 1)) if x][:8]
            label = "|".join(first)
            label = label if len(label) <= 80 else label[:77] + "..."
            out.append(f"  {quote_sheet(fws.title)}!{L(c1)}{r1}:{L(c2)}{r2} rows={r2 - r1 + 1} formulas={n} | first row: {label}")
    return out


def outline(path, max_rows: int = OUTLINE_ROWS) -> str:
    """The region index, then the workbook in the compact profile: regions longer than `max_rows` rows show their
    first and last rows only (the formulas and formats blocks still cover every row). Read the elided rows with
    read_range."""
    fwb, vwb = _load(path)
    text = dumps_workbook(fwb, vwb, Options(max_rows=max_rows, keep_tail=2))
    idx = ["```index", *index_lines(fwb, vwb, max_rows), "```", ""]
    head, sep, body = text.partition("\n# ")
    return head + "\n".join(idx) + sep + body if sep else text + "\n" + "\n".join(idx)


MAX_REGIONS = 40          # regions listed per sheet by the index-only outline


def index(path, max_regions: int = MAX_REGIONS) -> str:
    """Index-only outline: per sheet its used range and counts, then every region with its size, formula count and
    first row (a label preview, not data). No other cell values: read them with read_range. About 30 tokens a region."""
    fwb, vwb = _load(path)
    out = [f"{len(fwb.worksheets)} sheets. Regions are rectangles of non-empty cells; read any of them with read_range.",
           "```index"]
    for fws in fwb.worksheets:
        vws = vwb[fws.title]
        regions, loose = detect_regions(fws)
        nf = sum(1 for row in fws.iter_rows() for c in row if is_formula_cell(c))
        out.append(f"{quote_sheet(fws.title)}: used {fws.dimensions}, {len(regions)} regions, {len(loose)} loose cells, "
                   f"{nf} formulas")
        for (r1, c1, r2, c2) in regions[:max_regions]:
            n = sum(1 for r in range(r1, r2 + 1) for c in range(c1, c2 + 1) if is_formula_cell(fws.cell(row=r, column=c)))
            first = [x for x in (_shown(fws, vws, r1, c) for c in range(c1, c2 + 1)) if x][:5]
            label = "|".join(x if len(x) <= 30 else x[:27] + "..." for x in first)
            out.append(f"  {L(c1)}{r1}:{L(c2)}{r2} rows={r2 - r1 + 1} formulas={n} | {label}")
        if len(regions) > max_regions:
            out.append(f"  ... {len(regions) - max_regions} more regions; read_range {quote_sheet(fws.title)}!{fws.dimensions}")
        if loose:
            out.append("  loose cells: " + ", ".join(f"{L(c)}{r}" for r, c in loose[:12]) + (" ..." if len(loose) > 12 else ""))
    names = sorted(n for n, d in fwb.defined_names.items() if d.attr_text)
    out.append("```")
    if names:
        out.append(f"{len(names)} defined names: " + ", ".join(names[:30]) + (" ..." if len(names) > 30 else ""))
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ read_range

def read_ranges(path, refs: list[str], formats: bool = False) -> str:
    """Several ranges in one call; `formats` blocks left out unless asked."""
    import re
    parts = [read_range(path, r) for r in refs]
    text = "\n".join(parts)
    if not formats:
        text = re.sub(r"```formats\n.*?```\n\n?", "", text, flags=re.S)
    return text


def read_range(path, ref: str) -> str:
    """`Sheet!A1:F40` (or a single cell) as Cellprose: the region table clipped to the range, with its formulas and
    formats blocks. Front matter is left out."""
    fwb, vwb = _load(path)
    sheet, rng = split_ref(ref, fwb)
    if ":" not in rng:
        rng = f"{rng}:{rng}"
    range_boundaries(rng)
    text = dumps_workbook(fwb, vwb, Options(sheets=[sheet], cell_range=rng, legend=False))
    body = text.split("---\n", 2)[-1].lstrip("\n").split("\n# Names\n", 1)[0].rstrip() + "\n"
    return body if "## " in body or "```cells" in body else f"# Sheet: {quote_sheet(sheet)}\n\n(no cells in {rng})\n"


# ------------------------------------------------------------------ find

def find(path, text: str, sheet: str | None = None, limit: int = MAX_HITS) -> str:
    """Cells whose shown text contains `text` (case-insensitive), each with up to 6 non-empty cells to its right
    (`label mode`: the row a label names)."""
    fwb, vwb = _load(path)
    needle = text.strip().lower()
    if not needle:
        raise ValueError("text is empty")
    hits, total = [], 0
    for fws in fwb.worksheets:
        if sheet and fws.title.lower() != sheet.strip("'").lower():
            continue
        vws = vwb[fws.title]
        for row in fws.iter_rows():
            for c in row:
                if c.value is None:
                    continue
                shown = _shown(fws, vws, c.row, c.column)
                if needle not in shown.lower():
                    continue
                shown = shown if len(shown) <= 100 else shown[:97] + "..."
                total += 1
                if len(hits) >= limit:
                    continue
                right = []
                for cc in range(c.column + 1, min(fws.max_column, c.column + 40) + 1):
                    if fws.cell(row=c.row, column=cc).value is not None:
                        rv = _shown(fws, vws, c.row, cc)
                        right.append(f"{L(cc)}{c.row}: {rv if len(rv) <= 40 else rv[:37] + '...'}")
                        if len(right) == 6:
                            break
                hits.append(f"{quote_sheet(fws.title)}!{c.coordinate}: {shown}" + (" -> " + ", ".join(right) if right else ""))
    if not hits:
        return f"no cell contains {text!r}"
    more = f"\n... {total - len(hits)} more; narrow the text or pass sheet" if total > len(hits) else ""
    return "\n".join(hits) + more


# ------------------------------------------------------------------ trace

def _dims(fwb, sheet: str) -> tuple[int, int]:
    d = getattr(fwb, "_cellprose_dims", None)
    if d is not None and sheet in d:
        return d[sheet]
    ws = fwb[sheet]
    return ws.max_row, ws.max_column


def _refs(fwb, sheet: str, formula: str) -> list[tuple[str, int, int, int, int]]:
    """(sheet, c1, r1, c2, r2) for every range a formula reads; defined names resolved."""
    names = {n.lower(): d.attr_text for n, d in fwb.defined_names.items() if d.attr_text}
    if sheet in fwb.sheetnames:                       # a sheet-scoped name wins on its own sheet and is invisible elsewhere
        names.update({n.lower(): d.attr_text for n, d in fwb[sheet].defined_names.items() if d.attr_text})
    out = []
    for t in Tokenizer(formula).items:
        if t.type != "OPERAND" or t.subtype != "RANGE":
            continue
        v = names.get(t.value.lower(), t.value)
        for part in v.split(","):
            try:
                sh, rng = split_ref(part, fwb, sheet)
                max_r, max_c = _dims(fwb, sh)
                c1, r1, c2, r2 = range_boundaries(rng)
            except Exception:
                continue
            c1, r1 = c1 or 1, r1 or 1
            c2, r2 = c2 or max(c1, max_c), r2 or max(r1, max_r)
            if 1 <= r1 <= r2 <= MAX_ROW and 1 <= c1 <= c2 <= MAX_COL:
                out.append((sh, c1, r1, c2, r2))
    return out


def _populated(fwb, sh, c1, r1, c2, r2):
    """Coordinates inside the rectangle that hold a value or formula. Reads only: openpyxl keeps a cell object for every
    coordinate that was ever looked up, and for style-only cells, so presence in `_cells` says nothing."""
    return sorted((r, c) for (r, c), cell in fwb[sh]._cells.items()
                  if r1 <= r <= r2 and c1 <= c <= c2 and cell.value is not None)


def _cells(fwb, refs):
    for sh, c1, r1, c2, r2 in refs:
        n = (c2 - c1 + 1) * (r2 - r1 + 1)
        if n > MAX_EXPAND:                 # too big to enumerate: the populated cells inside it, not a silent drop
            for (r, c) in _populated(fwb, sh, c1, r1, c2, r2):
                yield f"{quote_sheet(sh)}!{L(c)}{r}"
            continue
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                yield f"{quote_sheet(sh)}!{L(c)}{r}"


class RectIndex:
    """Rectangles on sheets, looked up by the cell they contain. A lookup never tests a rectangle that misses the cell.

    A rectangle is cut into power-of-two blocks that together cover exactly its cells, and is filed under each block.
    A cell lies in one block of each size, so a lookup reads at most one list per block size in use, and everything in
    those lists contains the cell. Also used by engine/model.py."""

    def __init__(self):
        self._sheets: dict = {}             # sheet -> (sizes in use, block -> [items list of a rectangle, ...])
        self._items: dict = {}              # (sheet, rectangle) -> its items; equal rectangles are cut up once
        self._spans: dict = {}              # (sheet, row block, columns) -> the rectangles that share that strip

    @staticmethod
    def _cut(lo: int, hi: int):
        """(bits, number) of the aligned blocks of 2**bits positions that make up lo..hi (counted from 0)."""
        hi += 1
        while lo < hi:
            bits = (hi - lo).bit_length() - 1
            if lo:
                bits = min(bits, (lo & -lo).bit_length() - 1)
            yield bits, lo >> bits
            lo += 1 << bits

    def add(self, sheet: str, c1: int, r1: int, c2: int, r2: int, item) -> None:
        key = (sheet, c1, r1, c2, r2)
        items = self._items.get(key)
        if items is not None:
            items.append(item)
            return
        items = self._items[key] = [item]
        sizes, blocks = self._sheets.setdefault(sheet, (set(), {}))
        for rb, br in self._cut(r1 - 1, r2 - 1):
            strip = self._spans.get((sheet, rb, br, c1, c2))
            if strip is not None:
                strip.append(items)
                continue
            strip = self._spans[sheet, rb, br, c1, c2] = [items]
            for cb, bc in self._cut(c1 - 1, c2 - 1):
                sizes.add((rb, cb))
                blocks.setdefault((rb, br, cb, bc), []).append(strip)

    def at(self, sheet: str, r: int, c: int, done: set | None = None):
        """The item of every rectangle that contains the cell. A walk over many cells can pass the same `done` set each
        time: a block already reported in that walk is skipped, so the walk reports each block once."""
        sizes, blocks = self._sheets.get(sheet, ((), {}))
        for rb, cb in sizes:
            key = (rb, (r - 1) >> rb, cb, (c - 1) >> cb)
            strips = blocks.get(key)
            if strips is None:
                continue
            if done is not None:
                if (sheet, key) in done:
                    continue
                done.add((sheet, key))
            for strip in strips:
                for items in strip:
                    yield from items


class ArrayAreas:
    """The ranges of array formulas too large to list cell by cell, as rectangles: which array a cell belongs to, and
    which arrays a range overlaps. Blank cells of the array count, so a missing result is never taken for a blank."""

    def __init__(self):
        self._index = RectIndex()
        self._rects: dict = {}              # sheet -> [(c1, r1, c2, r2, anchor)]

    def __bool__(self) -> bool:
        return bool(self._rects)

    def add(self, sheet: str, c1: int, r1: int, c2: int, r2: int, anchor: str) -> None:
        self._index.add(sheet, c1, r1, c2, r2, anchor)
        self._rects.setdefault(sheet, []).append((c1, r1, c2, r2, anchor))

    def owner(self, sheet: str, r: int, c: int) -> str | None:
        return next(self._index.at(sheet, r, c), None) if sheet in self._rects else None

    def overlapping(self, sheet: str, c1: int, r1: int, c2: int, r2: int) -> set[str]:
        rects = self._rects.get(sheet, ())
        if len(rects) > (c2 - c1 + 1) * (r2 - r1 + 1):
            return {a for r in range(r1, r2 + 1) for c in range(c1, c2 + 1) for a in self._index.at(sheet, r, c)}
        return {a for x1, y1, x2, y2, a in rects if x1 <= c2 and c1 <= x2 and y1 <= r2 and r1 <= y2}


class _Arrays:
    """The array formulas of a workbook. Only the anchor (first cell) holds the formula, but it computes every cell."""

    def __init__(self, fwb):
        self.formulas: dict[str, str] = {}              # anchor -> "=..."
        self.others: dict[str, list[str]] = {}          # anchor -> the other cells; for a large array, the non-empty ones
        self.anchor_of: dict[str, str] = {}             # those cells -> their anchor
        self.large = ArrayAreas()
        remaining = MAX_INDEX_EDGES
        for ws in fwb.worksheets:
            q = quote_sheet(ws.title)
            for (r, c), cell in sorted(ws._cells.items()):
                if not is_array_anchor(cell):
                    continue
                me, text = f"{q}!{L(c)}{r}", cell.value.text or ""
                self.formulas[me] = text if text.startswith("=") else f"={text}"
                self.others[me] = []
                c1, r1, c2, r2 = range_boundaries(cell.value.ref or cell.coordinate)
                size = (c2 - c1 + 1) * (r2 - r1 + 1)
                if size > min(MAX_EXPAND, remaining):
                    self.large.add(q, c1, r1, c2, r2, me)
                    continue
                remaining -= size
                for a in _cells(fwb, [(ws.title, c1, r1, c2, r2)]):
                    self._claim(a, me)
            if self.large:
                for (r, c), cell in sorted(ws._cells.items()):
                    if cell.value is not None:
                        self._claim(f"{q}!{L(c)}{r}", self.large.owner(q, r, c))

    def _claim(self, a: str, anchor: str | None) -> None:
        if anchor and a != anchor and a not in self.anchor_of:
            self.anchor_of[a] = anchor
            self.others[anchor].append(a)

    def anchor(self, a: str) -> str | None:
        """The anchor of the array `a` belongs to (`a` itself for an anchor), or None."""
        if a in self.formulas:
            return a
        hit = self.anchor_of.get(a)
        if hit is None and self.large:
            sh, coord = a.rsplit("!", 1)
            c, r, _, _ = range_boundaries(coord)
            hit = self.large.owner(sh, r, c)
        return hit


def _arrays(fwb) -> _Arrays:
    hit = getattr(fwb, "_cellprose_arrays", None)
    if hit is None:
        hit = fwb._cellprose_arrays = _Arrays(fwb)
    return hit


class _DependentsIndex:
    """cell -> formulas reading it. Ranges past MAX_EXPAND or the edge budget are kept as rectangles and found by
    position, so a blank cell inside a huge range has the same dependents however many other lookups came first."""

    def __init__(self):
        self.small = defaultdict(set)
        self.big = []                       # (sheet, c1, r1, c2, r2, formula address)
        self.rects = RectIndex()            # the same rectangles, by position; sheets named as in addresses
        self.array_readers = defaultdict(set)     # anchor of a large array -> formulas reading any cell of it

    def add_big(self, sheet: str, c1: int, r1: int, c2: int, r2: int, me: str) -> None:
        self.big.append((sheet, c1, r1, c2, r2, me))
        self.rects.add(quote_sheet(sheet), c1, r1, c2, r2, me)

    def get(self, ref: str, default=(), done: set | None = None):
        out = set(self.small.get(ref, ()))
        if self.big:
            from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
            sh, coord = ref.rsplit("!", 1)
            col, row = coordinate_from_string(coord)
            out.update(self.rects.at(sh, row, column_index_from_string(col), done))
        return out or default


def _dependents_index(fwb):
    idx, arrays = _DependentsIndex(), _arrays(fwb)
    remaining = MAX_INDEX_EDGES
    for ws in fwb.worksheets:
        for (r, c), cell in sorted(ws._cells.items()):      # existing cells only: iter_rows would create the whole grid
            me = f"{quote_sheet(ws.title)}!{cell.coordinate}"
            formula = cell.value if is_formula_cell(cell) else arrays.formulas.get(me)
            if formula:
                for ref in _refs(fwb, ws.title, formula):
                    sh, c1, r1, c2, r2 = ref
                    size = (c2 - c1 + 1) * (r2 - r1 + 1)
                    for anchor in arrays.large.overlapping(quote_sheet(sh), c1, r1, c2, r2) if arrays.large else ():
                        idx.array_readers[anchor].add(me)
                        if size == 1:                   # a cell some formula names is listed even when it is blank
                            arrays._claim(f"{quote_sheet(sh)}!{L(c1)}{r1}", anchor)
                    # Keep single-cell edges directly indexed even when the range budget is exhausted.
                    if size > 1:
                        if size > min(MAX_EXPAND, remaining):
                            idx.add_big(sh, c1, r1, c2, r2, me)
                            continue
                        remaining -= size
                    for p in _cells(fwb, [ref]):
                        idx.small[p].add(me)
    return idx


def _order(fwb, ref):
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    sh, coord = ref.rsplit("!", 1)
    col, row = coordinate_from_string(coord)
    sh = _title(sh)
    return fwb.sheetnames.index(sh) if sh in fwb.sheetnames else 0, row, column_index_from_string(col)


def _value(fwb, vwb, ref):
    sh, coord = ref.rsplit("!", 1)
    sh = _title(sh)
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    col, row = coordinate_from_string(coord)
    key = (row, column_index_from_string(col))
    fc = fwb[sh]._cells.get(key)                       # a lookup by ws[coord] would create the cell
    vc = vwb[sh]._cells.get(key)
    shown = _result(vwb, sh, coord, vc.value if vc is not None else None)
    if fc is None or fc.value is None or fc.value == "":
        return f": (array result)  # {shown}" if _arrays(fwb).anchor(ref) else ": (empty)"
    if is_formula_cell(fc):
        return f"= {fc.value[1:]}  # {shown}"
    if is_array_anchor(fc):
        return f"= {(fc.value.text or '').removeprefix('=')}  # {shown} (array {fc.value.ref})"
    return ": " + fmt_value(fc.value)


def compress(fwb, cells) -> list[str]:
    """Cell addresses as ranges: runs down a column merged first (`daily!D87:D120`), then equal row spans across
    adjacent columns (`daily!D87:F120`)."""
    from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
    by_sheet = defaultdict(list)
    for ref in cells:
        sh, coord = ref.rsplit("!", 1)
        col, row = coordinate_from_string(coord)
        by_sheet[sh].append((column_index_from_string(col), row))
    out = []
    for sh in sorted(by_sheet, key=lambda x: fwb.sheetnames.index(_title(x)) if _title(x) in fwb.sheetnames else 0):
        runs = []                                   # (col, r1, r2)
        for c, r in sorted(by_sheet[sh]):
            if runs and runs[-1][0] == c and runs[-1][2] == r - 1:
                runs[-1] = (c, runs[-1][1], r)
            else:
                runs.append((c, r, r))
        blocks = []                                 # (c1, c2, r1, r2)
        for c, r1, r2 in sorted(runs, key=lambda x: (x[1], x[2], x[0])):
            if blocks and blocks[-1][2:] == (r1, r2) and blocks[-1][1] == c - 1:
                blocks[-1] = (blocks[-1][0], c, r1, r2)
            else:
                blocks.append((c, c, r1, r2))
        for c1, c2, r1, r2 in sorted(blocks, key=lambda b: (b[2], b[0])):
            a, b = f"{L(c1)}{r1}", f"{L(c2)}{r2}"
            out.append(f"{sh}!{a}" if a == b else f"{sh}!{a}:{b}")
    return out


def _peek(fwb, sheet: str, coord: str):
    """The cell object if the sheet has one, without creating it."""
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    col, row = coordinate_from_string(coord)
    return fwb[sheet]._cells.get((row, column_index_from_string(col)))


def trace(path, ref: str, dependents: bool = False, transitive: bool = False, limit: int = 200,
          compact: bool = False) -> str:
    """Precedents: the cells the formula at `ref` reads directly (ranges expanded). Dependents: the formula cells
    that read `ref` directly, or with transitive=True every cell whose value depends on it."""
    fwb, vwb = _load(path)
    sheet, coord = split_ref(ref, fwb)
    me = f"{quote_sheet(sheet)}!{coord}"
    head = f"{me}{_value(fwb, vwb, me)}"
    if not dependents:
        fc = _peek(fwb, sheet, coord)
        formula = fc.value if fc is not None and is_formula_cell(fc) else _arrays(fwb).formulas.get(_arrays(fwb).anchor(me))
        if formula is None:
            return head + "\n(not a formula: no precedents)"
        cells = sorted(set(_cells(fwb, _refs(fwb, sheet, formula))), key=lambda x: _order(fwb, x))
        title = f"{len(cells)} direct precedents"
    else:
        idx = _pair_index(fwb)
        arrays = _arrays(fwb)
        seen, todo, done = set(), [me], set()
        while todo:
            cur = todo.pop()
            hits = idx.get(cur, (), done)
            if cur in seen and cur in idx.array_readers:        # a large array was reached: whatever reads any of it
                hits = idx.array_readers[cur].union(hits)
            for d in hits:
                if d not in seen:
                    reached = [d, *arrays.others.get(d, ())]    # an array formula computes every cell of its array
                    seen.update(reached)
                    if transitive:
                        todo.extend(reached)
        seen.discard(me)
        cells = sorted(seen, key=lambda x: _order(fwb, x))
        title = f"{len(cells)} {'cells that depend on it' if transitive else 'direct dependents'}"
    if compact:                 # addresses only, merged into ranges; read values with read_range
        return "\n".join([head, f"{title}: " + ", ".join(compress(fwb, cells))])
    lines = [head, title + (f" (first {limit})" if len(cells) > limit else "") + ":"]
    lines += [f"{c}{_value(fwb, vwb, c)}" for c in cells[:limit]]
    return "\n".join(lines)


def _pair_index(fwb):
    """The dependents index, stored on the workbook object itself so it lives and dies with that object (an id()-keyed
    cache could hand a freed workbook's index to a new one that reuses the id)."""
    idx = getattr(fwb, "_cellprose_dependents", None)
    if idx is None:
        idx = _dependents_index(fwb)
        fwb._cellprose_dependents = idx
    return idx


# ------------------------------------------------------------------ whatif

def _all_values(path) -> dict:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    return {f"{quote_sheet(ws.title)}!{c.coordinate}": c.value for ws in wb.worksheets for row in ws.iter_rows()
            for c in row if c.value is not None}


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1)
    return a == b


def _saved_recalc(path: Path, edit=None, timeout: int = 300) -> dict:
    """Values after an openpyxl save (with `edit` = (sheet, coord, value) applied) and a LibreOffice recalculation.
    The unchanged baseline goes through the same round trip, so what the round trip itself changes cancels out."""
    import openpyxl
    import tempfile
    from .recalc import recalc_copy
    wb = openpyxl.load_workbook(path)
    if edit:
        wb[edit[0]][edit[1]].value = edit[2]
    tmp = Path(tempfile.mkdtemp(prefix="cellprose-whatif-")) / path.name
    out = None
    try:
        wb.save(tmp)
        out = recalc_copy(tmp, timeout=timeout)
        return _all_values(out)
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)
        if out is not None:
            shutil.rmtree(out.parent, ignore_errors=True)


_BASE_CACHE: dict = {}


def _base_values(path: str, digest: str, timeout: int = 300):
    """Baseline values, cached per (path, content digest) only: the timeout does not change the result. `path` is a
    private snapshot of the bytes the digest names."""
    key = digest
    if key not in _BASE_CACHE:
        if len(_BASE_CACHE) >= 4:
            _BASE_CACHE.pop(next(iter(_BASE_CACHE)))
        _BASE_CACHE[key] = _saved_recalc(Path(path), timeout=timeout)
    return _BASE_CACHE[key]


def whatif(path, cell: str, value=None, factor: float | None = None, timeout: int = 300) -> str:
    """Set `cell` to `value` (or multiply it by `factor`), recalculate with LibreOffice, and list every other cell whose
    value changes, as ranges. The file itself is not changed. `timeout` (seconds) bounds each of the two LibreOffice runs."""
    import openpyxl
    import tempfile
    src = Path(path)
    data = src.read_bytes()                               # one read: the loaded workbook, the edit and the baseline all use it
    digest = _digest(data)
    fwb, _ = _pair(src.name, digest, data)
    with tempfile.TemporaryDirectory(prefix="cellprose-whatif-snap-") as d:
        p = Path(d) / src.name
        p.write_bytes(data)
        sheet, coord = split_ref(cell, fwb)
        wb = openpyxl.load_workbook(p)
        old = wb[sheet][coord].value
        if factor is not None:
            if not isinstance(old, (int, float)) or isinstance(old, bool):
                raise ValueError(f"{sheet}!{coord} holds {old!r}, not a number")
            new = old * float(factor)
        else:
            new = value
        after = _saved_recalc(p, (sheet, coord, new), timeout)
        base = _base_values(str(p), digest, timeout)
    me = f"{quote_sheet(sheet)}!{coord}"
    changed = sorted((k for k in set(base) | set(after) if k != me and not _same(base.get(k), after.get(k))),
                     key=lambda x: _order(fwb, x))
    head = f"{me}: {old!r} -> {new!r}; {len(changed)} other cells change value"
    return head + (": " + ", ".join(compress(fwb, changed)) if changed else "")
