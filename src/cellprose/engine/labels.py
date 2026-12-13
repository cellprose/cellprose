"""Row labels, column headers and a label index.

A number in a model is usually named by the nearest text to its left (its row label) and the nearest text above it
(its column header). The index maps normalised (row label, column header) pairs to cells, so a question that names a
value by its labels can be resolved to an address without a model reading the grid.
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

from openpyxl.utils import get_column_letter as L

from .model import WorkbookModel, addr, is_num, parse_addr

HEADER_REACH = 25          # rows searched upward for a column header


def text_of(v) -> str | None:
    if not isinstance(v, str):
        return None
    s = " ".join(v.split())
    return s[:80] if re.search(r"[A-Za-z]", s) else None


def norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", (s or "").lower()).strip()


class Labels:
    def __init__(self, m: WorkbookModel):
        self.m = m
        self.grid: dict[str, dict[tuple[int, int], object]] = defaultdict(dict)
        for a, v in m.values.items():
            sh, r, c = parse_addr(a)
            self.grid[sh][(r, c)] = v
        self._index = None

    def row_label(self, sheet: str, r: int, c: int) -> tuple[str, str] | None:
        g = self.grid[sheet]
        for cc in range(c - 1, 0, -1):
            t = text_of(g.get((r, cc)))
            if t:
                return t, addr(sheet, r, cc)
        return None

    def col_header(self, sheet: str, r: int, c: int) -> tuple[str, str] | None:
        g = self.grid[sheet]
        for rr in range(r - 1, max(0, r - HEADER_REACH - 1), -1):
            t = text_of(g.get((rr, c)))
            if t:
                return t, addr(sheet, rr, c)
        return None

    def describe(self, a: str) -> str:
        sh, r, c = parse_addr(a)
        rl, ch = self.row_label(sh, r, c), self.col_header(sh, r, c)
        parts = []
        if rl:
            parts.append(f"row '{rl[0]}'")
        if ch:
            parts.append(f"column '{ch[0]}'")
        return ", ".join(parts)

    @property
    def index(self) -> dict[tuple[str, str, str], list[str]]:
        """(sheet, row label, column header), normalised -> numeric cells it names."""
        if self._index is None:
            idx = defaultdict(list)
            for sh, g in self.grid.items():
                for (r, c), v in g.items():
                    if not is_num(v) or hasattr(v, "isoformat"):
                        continue
                    rl, ch = self.row_label(sh, r, c), self.col_header(sh, r, c)
                    idx[(sh, norm(rl[0]) if rl else "", norm(ch[0]) if ch else "")].append(addr(sh, r, c))
            self._index = dict(idx)
        return self._index

    def lookup(self, row_label: str | None, col_header: str | None = None, sheet: str | None = None,
               limit: int = 5) -> list[tuple[float, str]]:
        """Candidate cells for a value named by its labels, best first, with a match score in [0, 1]."""
        want_r, want_c = norm(row_label), norm(col_header)
        sheets = [self.m.resolve_sheet(sheet)] if sheet else self.m.sheets
        scored = []
        for (sh, rl, ch), cells in self.index.items():
            if sh not in sheets:
                continue
            sr = _sim(want_r, rl) if want_r else 1.0
            sc = (_sim(want_c, ch) if want_c else 1.0) if want_c or not ch else 0.9
            s = sr * sc
            if s < 0.5:
                continue
            for a in cells:
                scored.append((round(s / (1 + 0.15 * (len(cells) - 1)), 4), a))
        scored.sort(key=lambda x: (-x[0], self.m.sheets.index(parse_addr(x[1])[0]), parse_addr(x[1])[1:]))
        return scored[:limit]

    def ground(self, text: str, max_occ: int = 20, limit: int = 60) -> list[str]:
        """Cells whose whole text appears in `text` as a phrase (case-insensitive), for strings that occur at most
        `max_occ` times in the workbook (an invoice number, a segment, a line item; not 'Paid' on 3,000 rows).
        Longer strings first."""
        if not hasattr(self, "_strings"):
            idx = defaultdict(list)
            for sh in self.m.sheets:
                for (r, c), v in self.grid[sh].items():
                    if isinstance(v, str):
                        n = norm(v)
                        if len(n) >= 3 and re.search(r"[a-z]", n):
                            idx[n].append(addr(sh, r, c))
            self._strings = idx
        q = " " + norm(text) + " "
        hits = [(n, cells) for n, cells in self._strings.items() if len(cells) <= max_occ and f" {n} " in q]
        hits.sort(key=lambda x: -len(x[0]))
        out = []
        for n, cells in hits:
            out += [c for c in cells if c not in out]
            if len(out) >= limit:
                break
        return out[:limit]

    def find_text(self, needle: str, sheet: str | None = None, limit: int = 30) -> list[str]:
        n = needle.strip().lower()
        out = []
        for sh in ([self.m.resolve_sheet(sheet)] if sheet else self.m.sheets):
            for (r, c), v in sorted(self.grid[sh].items()):
                if isinstance(v, str) and n in v.lower():
                    out.append(addr(sh, r, c))
                    if len(out) >= limit:
                        return out
        return out


def _sim(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 0.85 * min(len(a), len(b)) / max(len(a), len(b)) + 0.15
    return SequenceMatcher(None, a, b).ratio() * 0.9


def header_rows(m: WorkbookModel, sheet: str, r1: int, c1: int, r2: int, c2: int, max_rows: int = 3) -> list[int]:
    """Leading rows of a region that are mostly text (its headers)."""
    lab = []
    for r in range(r1, min(r2, r1 + max_rows - 1) + 1):
        vals = [m.values.get(addr(sheet, r, c)) for c in range(c1, c2 + 1)]
        vals = [v for v in vals if v is not None]
        if vals and sum(isinstance(v, str) for v in vals) >= max(1, 0.6 * len(vals)):
            lab.append(r)
        else:
            break
    return lab


def col_letters(c1: int, c2: int) -> list[str]:
    return [L(c) for c in range(c1, c2 + 1)]
