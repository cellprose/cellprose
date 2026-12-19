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
    text = dumps_workbook(fwb, vwb, Options(sheets=sheets, cell_range=cell_range, max_rows=max_rows,
                                            source=path.name, legend=legend))
    if sheets is None and cell_range is None and max_rows is None:
        _warn_if_altered(fwb, text)
    return text


def _warn_if_altered(fwb, text: str) -> None:
    """The text is one line per record, so a formula with a line break, or one that reads back differently because of
    the `  # ` result delimiter, cannot be reversed. Read the text back and warn about every formula or list
    validation that comes back different. The text is not changed (format 0.3 stays as it is)."""
    import warnings
    try:
        back = load(text)
    except ParseError as e:
        warnings.warn(f"the encoded text does not read back ({e}); do not decode it without checking", stacklevel=3)
        return
    from .writer import is_formula_cell
    bad = []
    for ws in fwb.worksheets:
        sh = next((s for s in back.sheets if s.name == ws.title), None)
        if sh is None:
            continue
        for row in ws.iter_rows():
            for c in row:
                if is_formula_cell(c):
                    got = sh.cells.get((c.row, c.column))
                    if got is None or got.formula != c.value[1:]:
                        bad.append(f"{ws.title}!{c.coordinate}")
        src_lists = sum(1 for dv in ws.data_validations.dataValidation if dv.type == "list" and not dv.formula2)
        split = [v for v in sh.validations if v[1] == "list" and v[4] is not None]
        if len(split) > 0 and src_lists:
            bad.append(f"{ws.title} (list validation)")        # a literal containing the `;` separator reads back as two operands
    if bad:
        more = f" and {len(bad) - 5} more" if len(bad) > 5 else ""
        warnings.warn(f"{len(bad)} formula or validation record(s) would not decode to the original: "
                      f"{', '.join(bad[:5])}{more}. The text cannot carry them exactly; keep the .xlsx as the source",
                      stacklevel=3)
