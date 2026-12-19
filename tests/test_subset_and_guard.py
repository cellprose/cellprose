"""Audit F09 and F10: the ambiguity warning covers every option set and flags only real losses, and a subset export
cannot become a workbook through any public route. Format 0.3 is unchanged: the version line stays `cellprose: 0.3`."""
import warnings

import openpyxl
import pytest
import xlsxwriter
from openpyxl.worksheet.datavalidation import DataValidation

import cellprose
from cellprose.cli import main


def book(tmp_path, cells, validations=()):
    p = tmp_path / "b.xlsx"
    with xlsxwriter.Workbook(p) as wb:
        for name, rows in cells.items():
            ws = wb.add_worksheet(name)
            for coord, (formula, cache) in rows.items():
                ws.write_formula(coord, formula, None, cache)
    if validations:
        w = openpyxl.load_workbook(p)
        for sheet, kind, op, f1, f2, ref in validations:
            dv = DataValidation(type=kind, operator=op, formula1=f1, formula2=f2)
            w[sheet].add_data_validation(dv)
            dv.add(ref)
        w.save(p)
    return p


AMBIGUOUS = ('="North  # 5"', "North  # 5")


def dumps(p, **kw):
    return cellprose.dumps(p, recalc="never", **kw)


def bytes_of(p, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return dumps(p, **kw)


@pytest.mark.parametrize("kw", [{}, {"sheets": ["Data"]}, {"cell_range": "A1:B2"}, {"max_rows": 5}, {"sheets": ["Data"], "cell_range": "A1:A1"}])
def test_an_ambiguous_formula_in_the_emitted_selection_warns_for_every_option(tmp_path, kw):
    p = book(tmp_path, {"Data": {"A1": AMBIGUOUS}, "Other": {"A1": ("=1+1", 2)}})
    with pytest.warns(UserWarning, match="Data!A1"):
        dumps(p, **kw)


def test_the_selection_decides_not_the_workbook(tmp_path):
    p = book(tmp_path, {"Data": {"A1": ("=1+1", 2)}, "Other": {"A1": AMBIGUOUS}})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        dumps(p, sheets=["Data"])                       # the ambiguous cell is on a sheet that was not written
    p2 = book(tmp_path, {"Data": {"A1": ("=1+1", 2), "C5": AMBIGUOUS}})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        dumps(p2, cell_range="A1:B2")                   # and here outside the range


def test_an_ambiguous_cell_in_elided_rows_is_not_reported(tmp_path):
    rows = {f"A{i}": ("=1+1", 2) for i in range(1, 30)}
    rows["A15"] = AMBIGUOUS                              # row 15 is elided with max_rows=6 (head 3 + tail 3)
    p = book(tmp_path, {"Data": rows})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        dumps(p, max_rows=6)


def test_the_text_is_byte_identical_with_and_without_the_warning(tmp_path):
    p = book(tmp_path, {"Data": {"A1": AMBIGUOUS}})
    from cellprose.writer import Options, dumps_workbook, load_pair
    fwb, vwb = load_pair(p)
    for kw in ({}, {"sheets": ["Data"]}, {"cell_range": "A1:B2"}):
        assert bytes_of(p, **kw) == dumps_workbook(fwb, vwb, Options(source=p.name, legend=True, **kw))


@pytest.mark.parametrize("validation", [
    ("Data", "list", None, '"North,West,East"', None, "B1"),          # ordinary literal list
    ("Data", "list", None, "$D$1:$D$4", None, "B1"),                  # range list
    ("Data", "whole", "between", "1", "10", "B1"),                    # formula2 on a non-list is normal
    ("Data", "decimal", "greaterThan", "0", None, "B1"),
])
def test_benign_validations_do_not_warn(tmp_path, validation):
    p = book(tmp_path, {"Data": {"A1": ("=1+1", 2)}}, [validation])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        dumps(p)


def test_a_list_literal_containing_the_separator_warns(tmp_path):
    p = book(tmp_path, {"Data": {"A1": ("=1+1", 2)}}, [("Data", "list", None, '"North ; West,East"', None, "B1")])
    with pytest.warns(UserWarning, match="list validation"):
        dumps(p)


def subset_text(tmp_path):
    p = book(tmp_path, {"Data": {"A1": ("=1+1", 2)}, "Other": {"A1": ("=2+2", 4)}})
    w = openpyxl.load_workbook(p)
    from openpyxl.workbook.defined_name import DefinedName
    w["Other"].defined_names["Local"] = DefinedName("Local", attr_text="Other!$A$1")
    w["Data"].defined_names["Mine"] = DefinedName("Mine", attr_text="Data!$A$1")
    w.save(p)
    return p, dumps(p, sheets=["Data"])


def test_a_subset_that_keeps_no_name_of_an_excluded_sheet_parses(tmp_path):
    p, text = subset_text(tmp_path)
    assert "Other!Local" not in text and "Data!Mine" in text            # scoped names follow the sheets that were written
    wb = cellprose.load(text)
    assert wb.meta["profile"] == "subset" and wb.meta["cellprose"] == "0.3"       # the format version did not change


def test_every_public_route_from_a_subset_to_a_workbook_is_refused(tmp_path):
    _, text = subset_text(tmp_path)
    wb = cellprose.load(text)
    with pytest.raises(cellprose.CompactProfileError):
        wb.to_openpyxl()
    with pytest.raises(cellprose.CompactProfileError):
        wb.to_xlsx(tmp_path / "out.xlsx")
    f = tmp_path / "sub.sheet.md"
    f.write_text(text, encoding="utf-8")
    assert main(["decode", str(f), "-o", str(tmp_path / "out2.xlsx")]) == 1
    assert not (tmp_path / "out.xlsx").exists() and not (tmp_path / "out2.xlsx").exists()


def test_subset_and_compact_together_are_compact(tmp_path):
    rows = {f"A{i}": ("=1+1", 2) for i in range(1, 30)}
    p = book(tmp_path, {"Data": rows, "Other": {"A1": ("=1", 1)}})
    text = dumps(p, sheets=["Data"], max_rows=6)
    assert "profile: compact" in text and "profile: subset" not in text
    with pytest.raises(cellprose.CompactProfileError):
        cellprose.load(text)


def test_a_complete_file_still_round_trips(tmp_path):
    p, _ = subset_text(tmp_path)
    full = cellprose.load(dumps(p))
    assert "profile" not in full.meta
    full.to_xlsx(tmp_path / "back.xlsx")
    assert openpyxl.load_workbook(tmp_path / "back.xlsx")["Other"].defined_names["Local"].attr_text == "Other!$A$1"


def test_a_list_validation_that_round_trips_does_not_warn_because_a_neighbour_looks_like_one_that_does_not(tmp_path):
    """The old heuristic warned whenever a sheet had a plain list rule and any list rule parsed with a second formula,
    although the second one round-tripped exactly."""
    p = book(tmp_path, {"Data": {"A1": ("=1+1", 2)}},
             [("Data", "list", None, '"a,b"', None, "B1"), ("Data", "list", None, "$D$1:$D$3", "$E$1", "C1")])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        dumps(p)
