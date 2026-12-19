"""Encoding warns when the one-line text cannot carry a record back exactly (review 84af0cf, specialist 01). The format
itself is unchanged; the writer's output is byte-identical and only a warning is added."""
import warnings

import openpyxl
import pytest
import xlsxwriter

import cellprose


def book(tmp_path, formula, cache):
    p = tmp_path / "b.xlsx"
    with xlsxwriter.Workbook(p) as wb:
        wb.add_worksheet("Data").write_formula("A1", formula, None, cache)
    return p


def test_ordinary_formulas_do_not_warn(tmp_path):
    p = book(tmp_path, '="North"', "North")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        cellprose.dumps(p, recalc="never")


def test_a_result_that_contains_the_delimiter_warns(tmp_path):
    p = book(tmp_path, '="North  # 5"', "North  # 5")
    with pytest.warns(UserWarning, match=r"Data!A1"):
        cellprose.dumps(p, recalc="never")


def test_a_formula_with_a_line_break_warns(tmp_path):
    p = book(tmp_path, "=SUM(1,\n2)", 3)
    with pytest.warns(UserWarning, match="read back|would not decode"):
        cellprose.dumps(p, recalc="never")


def test_a_list_literal_with_the_separator_warns(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    dv = openpyxl.worksheet.datavalidation.DataValidation(type="list", formula1='"North ; West,East"')
    ws.add_data_validation(dv)
    dv.add("A1")
    p = tmp_path / "v.xlsx"
    wb.save(p)
    with pytest.warns(UserWarning, match="list validation"):
        cellprose.dumps(p, recalc="never")


def test_the_text_itself_is_unchanged_by_the_guard(tmp_path):
    p = book(tmp_path, '="North  # 5"', "North  # 5")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a = cellprose.dumps(p, recalc="never")
    from cellprose.writer import dumps_workbook, Options, load_pair
    fwb, vwb = load_pair(p)
    assert a == dumps_workbook(fwb, vwb, Options(source=p.name, legend=True))
