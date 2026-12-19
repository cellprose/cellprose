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
