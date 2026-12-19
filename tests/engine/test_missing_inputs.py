"""A total over formulas with no cached value must refuse, not silently count them as zero (review 84af0cf, probe 04)."""
import openpyxl
import pytest

from cellprose.engine import run_operation


@pytest.fixture
def uncached(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["A2"] = 10, "=A1*2"          # written by openpyxl: A2 has no cached value
    ws["B1"], ws["B2"], ws["C1"], ws["C2"] = "k", "k", "Amt", None
    p = tmp_path / "cache.xlsx"
    wb.save(p)
    return p


def test_sum_over_an_uncached_formula_refuses(uncached):
    with pytest.raises(ValueError, match="no cached value"):
        run_operation(uncached, {"op": "calc", "expr": "SUM(Sheet!A1:A2)"})


def test_complete_inputs_still_compute(uncached):
    assert run_operation(uncached, {"op": "calc", "expr": "Sheet!A1*2"}) == 20
    assert run_operation(uncached, {"op": "calc", "expr": "SUM(Sheet!A1:A1)"}) == 10


# ---- audit F02/F03: typed calculation state -------------------------------------------------------------------
import zipfile

import pytest
from openpyxl.worksheet.formula import ArrayFormula

from cellprose.engine import run_operation


def _op(p, op, tmp_path):
    return run_operation(p, op, tmp_path / "cache")


def _query(p, tmp_path, **kw):
    return _op(p, {"op": "query", "table": "Sheet", "column": "Amount", **kw}, tmp_path)


def _filter_book(p, cached):
    if not cached:                      # openpyxl writes formulas without caches
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Status", "Amount", "Group"])
        ws.append(["Paid", 10, "North"])
        ws.append(['="Paid"', 100, '="West"'])
        wb.save(p)
        return
    xlsxwriter = pytest.importorskip("xlsxwriter")
    with xlsxwriter.Workbook(p) as wb:
        ws = wb.add_worksheet("Sheet")
        ws.write_row("A1", ["Status", "Amount", "Group"])
        ws.write_row("A2", ["Paid", 10, "North"])
        ws.write_formula("A3", '="Paid"', None, "Paid")
        ws.write("B3", 100)
        ws.write_formula("C3", '="West"', None, "West")


def test_uncached_filter_or_group_key_is_refused_not_undercounted(tmp_path):
    p = tmp_path / "u.xlsx"
    _filter_book(p, cached=False)
    with pytest.raises(Exception, match="no cached value"):
        _query(p, tmp_path, where=[["Status", "=", "Paid"]])
    with pytest.raises(Exception, match="no cached value"):
        _query(p, tmp_path, where=[["Status", "=", "Paid"]], agg="count")
    with pytest.raises(Exception, match="no cached value"):
        _query(p, tmp_path, group_by="Group", pick="max")


def test_cached_filter_counts_both_rows(tmp_path):
    p = tmp_path / "c.xlsx"
    _filter_book(p, cached=True)
    assert _query(p, tmp_path, where=[["Status", "=", "Paid"]]) == 110
    assert _query(p, tmp_path, where=[["Status", "=", "Paid"]], agg="count") == 2
    assert _query(p, tmp_path, group_by="Group", pick="max") == "West"


def test_an_independent_condition_that_excludes_the_row_makes_the_unknown_irrelevant(tmp_path):
    p = tmp_path / "x.xlsx"
    _filter_book(p, cached=False)
    # row 3 (Amount 100) is excluded by Amount < 50 regardless of its unknown Status; row 2 matches
    assert _query(p, tmp_path, where=[["Amount", "<", 50], ["Status", "=", "Paid"]], agg="count") == 1


def test_array_owner_without_cache_and_cached_error_are_refused(tmp_path):
    p = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["B2"], ws["B3"] = 10, 5
    ws["D2"], ws["D3"] = 10, None
    ws["D3"] = ArrayFormula(ref="D3", text="=B2*2")
    wb.save(p)
    with pytest.raises(Exception, match="no cached value"):
        _op(p, {"op": "calc", "expr": "SUM(Sheet!D2:D3)"}, tmp_path)
    xlsxwriter = pytest.importorskip("xlsxwriter")
    e = tmp_path / "e.xlsx"
    with xlsxwriter.Workbook(e) as wb2:
        w = wb2.add_worksheet("Sheet")
        w.write("A1", "Amount")
        w.write("A2", 10)
        w.write_formula("A3", "=1/0", None, "#DIV/0!")
        w.write("A4", 5)
    with pytest.raises(Exception, match="#DIV/0!"):
        _op(e, {"op": "calc", "expr": "SUM(Sheet!A2:A4)"}, tmp_path)
    with pytest.raises(Exception, match="#DIV/0!"):
        _query(e, tmp_path, agg="sum")


def _cached_values_book(p):
    xlsxwriter = pytest.importorskip("xlsxwriter")
    with xlsxwriter.Workbook(p) as wb:
        ws = wb.add_worksheet("Sheet")
        ws.write("A1", "Amount")
        ws.write("A2", 10)
        ws.write_formula("A3", "=0", None, 0)
        ws.write_formula("A4", '=""', None, "")
        ws.write("A6", 5)
        ws.write("B7", "keeps A5 and A7 inside the used range")
    tmp = p.with_suffix(".tmp")
    with zipfile.ZipFile(p) as src, zipfile.ZipFile(tmp, "w") as dst:      # a real "" result: t="str" with an empty <v>
        for part in src.infolist():
            blob = src.read(part)
            if part.filename == "xl/worksheets/sheet1.xml":
                old = b'<c r="A4"><f>""</f><v></v></c>'
                assert old in blob
                blob = blob.replace(old, b'<c r="A4" t="str"><f>""</f><v></v></c>')
            dst.writestr(part, blob)
    tmp.replace(p)


def test_cached_empty_string_zero_and_true_blank_are_known(tmp_path):
    p = tmp_path / "k.xlsx"
    _cached_values_book(p)
    assert _op(p, {"op": "calc", "expr": "SUM(Sheet!A2:A7)"}, tmp_path) == 15       # A5 blank, A4 "", A3 zero
    assert _op(p, {"op": "calc", "expr": "AVERAGE(Sheet!A2:A7)"}, tmp_path) == 5      # zero counts, "" and blank do not
    assert _query(p, tmp_path, agg="sum") == 15
    assert _op(p, {"op": "value", "cell": "Sheet!A4"}, tmp_path) == ""


def test_a_never_calculated_formula_beside_cached_ones_is_still_refused(tmp_path):
    p = tmp_path / "m.xlsx"
    _cached_values_book(p)
    wb = openpyxl.load_workbook(p)
    wb.active["A5"] = "=A2*2"                   # openpyxl drops every cache on save, so only A5-style cells are unknown...
    wb.save(p)                                   # ...which is the point: all formulas are now uncached
    with pytest.raises(Exception, match="no cached value"):
        _op(p, {"op": "calc", "expr": "SUM(Sheet!A2:A7)"}, tmp_path)
