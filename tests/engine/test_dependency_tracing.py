"""Engine dependency tracing (cellprose.engine.model; cellprose/tools.py is frozen for the posted benchmark and is not changed here) must not silently drop edges (review 84af0cf: SUM(A1:A50001) had no precedents; a sheet-local
name resolved to another sheet's cell). Synthetic workbooks only."""
import openpyxl
import pytest
from openpyxl.workbook.defined_name import DefinedName

from cellprose.engine import model


@pytest.mark.parametrize("n", [49_999, 50_000, 50_001, 60_000])
def test_range_edges_are_kept_across_the_expansion_limit(tmp_path, n):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws[f"A{n}"] = 1, 2
    ws["B1"] = f"=SUM(A1:A{n})"
    p = tmp_path / "long.xlsx"
    wb.save(p)
    m = model.load(p)
    assert {"Sheet!A1", f"Sheet!A{n}"} <= m.precedents("Sheet!B1")
    assert "Sheet!B1" in m.dependents("Sheet!A1")
    assert "Sheet!B1" in m.dependents(f"Sheet!A{n}")


def _two_sheet_names(tmp_path, only_east=False):
    wb = openpyxl.Workbook()
    wb.active.title = "East"
    wb.create_sheet("West")
    for i, s in enumerate(wb.worksheets):
        s["A1"] = i + 1
        s["B1"] = "=Rate*2"
        if not (only_east and s.title == "West"):
            s.defined_names.add(DefinedName("Rate", attr_text=f"'{s.title}'!$A$1"))
    p = tmp_path / "names.xlsx"
    wb.save(p)
    return p


def test_sheet_local_names_resolve_on_their_own_sheet(tmp_path):
    p = _two_sheet_names(tmp_path)
    m = model.load(p)
    assert m.precedents("West!B1") == {"West!A1"} and m.precedents("East!B1") == {"East!A1"}


def test_a_local_name_is_not_visible_on_another_sheet(tmp_path):
    p = _two_sheet_names(tmp_path, only_east=True)
    m = model.load(p)
    assert m.precedents("East!B1") == {"East!A1"}
    assert m.precedents("West!B1") == set()          # Excel gives #NAME? there; never borrow East's name

