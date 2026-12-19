"""Cellprose: a plain-text format for spreadsheet workbooks, with formulas and cell addresses, that GitHub renders."""
from __future__ import annotations

from pathlib import Path

from . import _sparse

_sparse.install()      # before anything imports load_pair from writer

from .reader import CompactProfileError, ParseError, Workbook, load, load_file
from .recalc import discard
from .writer import VERSION, Options, dumps_workbook, load_pair, needs_recalc, restore_external

__all__ = ["dumps", "load", "load_file", "Workbook", "ParseError", "CompactProfileError", "VERSION", "Options"]
__version__ = "0.4.0"


def dumps(path: str | Path, *, sheets: list[str] | None = None, cell_range: str | None = None,
          max_rows: int | None = None, recalc: str = "auto", legend: bool = True) -> str:
    """Return a workbook (.xlsx/.xlsm) as Cellprose text.

    recalc: "auto" recalculates with LibreOffice only when formulas lack cached values and LibreOffice is
    installed; "always" forces it; "never" leaves missing values as `?`.
    legend: write the row-number legend after the front matter (SPEC 3.1); False gives the v0.3.0 text.
    """
    path = Path(path)
    src = path
    if recalc == "always" or (recalc == "auto" and needs_recalc(path)):
        from .recalc import recalc_copy, soffice
        if recalc == "always" or soffice():
            src = recalc_copy(path)
    try:
        fwb, vwb = load_pair(src)
        if src != path:
            restore_external(fwb, vwb, path)
    finally:
        if src != path:
            discard(src)        # the recalculated copy is a temp file; both workbooks are in memory now
    opts = Options(sheets=sheets, cell_range=cell_range, max_rows=max_rows, source=path.name, legend=legend)
    text = dumps_workbook(fwb, vwb, opts)
    _warn_if_altered(fwb, vwb, text, opts)
    return text


def _warn_if_altered(fwb, vwb, text: str, opts: Options) -> None:
    """The text is one line per record, so a formula with a line break, or a result or list literal that reads back
    differently because of the `  # ` and ` ; ` delimiters, cannot be reversed. Read the text back and warn about every
    formula or list validation *in what was emitted* that comes back different. The text is not changed (format 0.3
    stays as it is): this only adds a warning, for every option set. With sheets, a range or max_rows, only the
    selected sheets and cells, and rows that were not elided, are checked."""
    import warnings
    from openpyxl.utils import range_boundaries
    from .writer import is_formula_cell, validation_lines  # noqa: F401
    partial = bool(opts.sheets or opts.cell_range or opts.max_rows)
    if opts.max_rows:                       # an elided text cannot be parsed; read back the same selection without elision
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            text = dumps_workbook(fwb, vwb, Options(sheets=opts.sheets, cell_range=opts.cell_range, source=opts.source,
                                                    legend=opts.legend))
    try:
        back = load(text)
    except ParseError as e:
        warnings.warn(f"the encoded text does not read back ({e}); do not decode it without checking", stacklevel=3)
        return
    bounds = range_boundaries(opts.cell_range) if opts.cell_range else None
    elided: dict[str, list[tuple[int, int]]] = {}
    for item in opts.elided:
        sheet, rows = item.rsplit("!", 1)
        lo, hi = rows.split("-")
        elided.setdefault(sheet, []).append((int(lo), int(hi)))
    bad = []
    for ws in fwb.worksheets:
        if opts.sheets and ws.title not in opts.sheets:
            continue
        sh = next((s for s in back.sheets if s.name == ws.title), None)
        if sh is None:
            continue
        for (r, c), cell in sorted(ws._cells.items()):
            if not is_formula_cell(cell):
                continue
            if bounds and not (bounds[1] <= r <= bounds[3] and bounds[0] <= c <= bounds[2]):
                continue
            if any(lo <= r <= hi for lo, hi in elided.get(ws.title, ())):
                continue
            got = sh.cells.get((r, c))
            if got is None or got.formula != cell.value[1:]:
                bad.append(f"{ws.title}!{cell.coordinate}")
        expected = sorted(((str(rng), dv.type, dv.operator or None, dv.formula1, dv.formula2 if dv.formula2 is not None else None)
                          for dv in ws.data_validations.dataValidation
                          if dv.type not in (None, "none", "any") and dv.formula1 is not None
                          for rng in str(dv.sqref).split()), key=repr)
        got_v = sorted(((rng, kind, op, f1, f2) for rng, kind, op, f1, f2 in sh.validations), key=repr)
        if expected != got_v:
            bad.append(f"{ws.title} (list validation)" if any(e[1] == "list" for e in expected) else f"{ws.title} (validation)")
    if bad:
        more = f" and {len(bad) - 5} more" if len(bad) > 5 else ""
        scope = " in the selection that was written" if partial else ""
        warnings.warn(f"{len(bad)} formula or validation record(s){scope} would not decode to the original: "
                      f"{', '.join(bad[:5])}{more}. The text cannot carry them exactly; keep the .xlsx as the source",
                      stacklevel=3)
