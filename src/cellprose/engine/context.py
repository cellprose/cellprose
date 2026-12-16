"""Question-aware context: a small Cellprose slice holding what a question needs, instead of the whole workbook.

    focused(path, model, questions, budget=6000) -> Slice(text, covered, tokens, seeds)

How the slice is chosen (no model call):
  1. Seeds: every address or range written in the questions, plus cells whose text matches a quoted phrase, plus the
     numeric cells a quoted (row label, column header) pair names.
  2. Evidence: each seed formula's direct precedents, each seed's direct dependents (capped), so one hop of the formula
     graph around the question is in view.
  3. Regions: the Cellprose regions holding evidence, cut to row bands around the evidence (plus the region's header
     rows); very wide regions are cut to the evidence columns plus the first two columns (labels).
  4. Rendering: each band as Cellprose text with its formulas block (cellprose.tools.read_ranges), after a short index
     of the workbook, until the token budget is spent (evidence nearest the seeds first).

`covered` is the set of cells whose values are visible in the slice; research/dominance/audit/context_recall.py
measures how often it holds every cell a ground-truth answer needs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from openpyxl.utils import get_column_letter as L

from .labels import Labels, header_rows
from .model import WorkbookModel, addr, parse_addr

QUOTED = re.compile(r"'((?:[^']|'')+)'|\"([^\"]+)\"")
ROW = re.compile(r"row labell?ed '((?:[^']|'')*)'")
COL = re.compile(r"column headed '((?:[^']|'')*)'")
SHEETQ = re.compile(r"(?:in the sheet|on sheet|sheet) '((?:[^']|'')*)'")
BAND = 2                  # rows of context above and below each evidence row
MAX_DEPENDENTS = 40


def tokens(text: str) -> int:
    try:
        import tiktoken
        return len(tiktoken.get_encoding("o200k_base").encode(text, disallowed_special=()))
    except Exception:
        return int(len(text) / 3.5)


@dataclass
class Slice:
    text: str
    covered: set[str]
    tokens: int
    seeds: list[str] = field(default_factory=list)
    ranges: list[str] = field(default_factory=list)


def _regions(path, m: WorkbookModel):
    from ..tools import _load
    from ..writer import detect_regions
    fwb, _ = _load(path)
    out = {}
    for ws in fwb.worksheets:
        regs, loose = detect_regions(ws)
        out[ws.title] = list(regs) + [(r, c, r, c) for r, c in loose]
    return out


def _find_region(regions, sheet, r, c):
    for (r1, c1, r2, c2) in regions.get(sheet, ()):
        if r1 <= r <= r2 and c1 <= c <= c2:
            return (r1, c1, r2, c2)
    return None


def addr_regex(m: WorkbookModel):
    """A1 references qualified with one of this workbook's own sheet names (quoted or not), longest names first, so
    'Consider the cell Var. Rpt EPMI!K41' yields Var. Rpt EPMI!K41 and not a sheet called 'Consider the cell Var...'."""
    names = sorted(m.sheets, key=len, reverse=True)
    alts = []
    for n in names:
        alts.append("'" + re.escape(n.replace("'", "''")) + "'")
        alts.append("'" + re.escape(n.strip().replace("'", "''")) + "'")
        alts.append(re.escape(n.strip()))
    return re.compile(r"(?<![A-Za-z0-9_])((?:" + "|".join(alts) + r")!\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)")


def seeds_from(m: WorkbookModel, lab: Labels, text: str) -> list[str]:
    out = []
    for mm in addr_regex(m).finditer(text):
        ref = mm.group(1)
        try:
            if ":" in ref.split("!")[-1]:
                from .engine import expand_range
                cells = expand_range(m, ref)
                out += cells if len(cells) <= 400 else cells[:1] + cells[-1:]
            else:
                out.append(m.norm(ref))
        except Exception:
            continue
    rl, ch, sh = ROW.search(text), COL.search(text), SHEETQ.search(text)
    if rl or ch:
        try:
            for _, a in lab.lookup(rl.group(1).replace("''", "'") if rl else None,
                                   ch.group(1).replace("''", "'") if ch else None,
                                   sh.group(1).replace("''", "'") if sh else None, limit=3):
                out.append(a)
        except Exception:
            pass
    for mm in QUOTED.finditer(text):
        phrase = (mm.group(1) or mm.group(2) or "").replace("''", "'")
        if len(phrase) < 2 or phrase in m.sheets:
            continue
        out += lab.find_text(phrase, limit=4)
    out += lab.ground(text)
    seen, uniq = set(), []
    for a in out:
        if a not in seen:
            seen.add(a)
            uniq.append(a)
    return uniq


def full_text(path) -> str:
    """The whole workbook as the shipped v0.3 writer prints it (what the published cellprose_v03 arm reads)."""
    from .. import writer
    fwb, vwb = writer.load_pair(path)
    return writer.dumps_workbook(fwb, vwb)


def focused(path, m: WorkbookModel, questions: list[str], budget: int = 6000, with_index: bool = True,
            whole_if_fits: bool = True) -> Slice:
    """The slice for `questions`. A workbook whose whole text fits the budget is sent whole."""
    from ..tools import index as cp_index
    from ..tools import read_ranges
    if whole_if_fits:
        whole = full_text(path)
        t = tokens(whole)
        if t <= budget:
            return Slice(text=whole, covered=set(m.values), tokens=t, seeds=[], ranges=["(whole workbook)"])
    lab = Labels(m)
    regions = _regions(path, m)
    seeds = []
    for q in questions:
        seeds += [s for s in seeds_from(m, lab, q) if s not in seeds]
    # evidence in three tiers, nearest first: the seeds, their precedents, their dependents. Every tier is rendered
    # (as far as the budget allows) before the next, so a seed is never crowded out by another seed's neighbours.
    tiers = [list(seeds), [], []]
    seen = set(seeds)
    for s in seeds:
        for p in sorted(m.precedents(s)):
            if p not in seen:
                seen.add(p)
                tiers[1].append(p)
    for s in seeds:
        for d in sorted(m.dependents(s))[:MAX_DEPENDENTS]:
            if d not in seen:
                seen.add(d)
                tiers[2].append(d)
    head = ""
    if with_index:
        head = cp_index(path)
        if tokens(head) > budget // 3:
            head = "\n".join(head.splitlines()[: max(8, (budget // 3) // 25)]) + "\n... (index cut)\n"
    used = tokens(head)
    parts, covered, ranges, headed = [], set(), [], set()
    for tier in tiers:
        bands: dict[tuple, set[int]] = {}
        cols: dict[tuple, set[int]] = {}
        order = []
        for a in tier:
            try:
                sh, r, c = parse_addr(a)
            except Exception:
                continue
            if a in covered:
                continue
            reg = _find_region(regions, sh, r, c)
            if reg is None:
                continue
            key = (sh, *reg)
            if key not in bands:
                bands[key], cols[key] = set(), set()
                order.append(key)
            bands[key].update(range(max(reg[0], r - BAND), min(reg[2], r + BAND) + 1))
            cols[key].add(c)
        for key in order:
            sh, r1, c1, r2, c2 = key
            rows = set(bands[key])
            if key not in headed:
                rows |= set(header_rows(m, sh, r1, c1, r2, c2))
            if c2 - c1 + 1 > 30:
                keep = sorted({c1, c1 + 1} | {x for c in cols[key] for x in range(c - 2, c + 3) if c1 <= x <= c2})
                col_spans = _spans(keep)
            else:
                col_spans = [(c1, c2)]
            qsh = f"'{sh}'" if any(ch in sh for ch in " -#&()'+,!.") else sh
            for ra, rb in _spans(rows):
                for ca, cb in col_spans:
                    if all(addr(sh, r, c) in covered for r in range(ra, rb + 1) for c in range(ca, cb + 1)):
                        continue
                    rng = f"{qsh}!{L(ca)}{ra}:{L(cb)}{rb}"
                    try:
                        txt = read_ranges(path, [rng])
                    except Exception:
                        continue
                    t = tokens(txt)
                    if used + t > budget and parts:
                        continue
                    parts.append(txt)
                    used += t
                    ranges.append(rng)
                    headed.add(key)
                    covered.update(addr(sh, r, c) for r in range(ra, rb + 1) for c in range(ca, cb + 1))
    body = "\n".join(parts)
    text = (head + "\n" if head else "") + ("Cells relevant to the questions (Cellprose ranges):\n\n" + body if body else "")
    return Slice(text=text, covered=covered, tokens=tokens(text), seeds=seeds, ranges=ranges)


def _spans(nums):
    nums = sorted(set(nums))
    out = []
    for n in nums:
        if out and n == out[-1][1] + 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out
