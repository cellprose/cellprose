"""The MCP-side tools (cellprose.tools) have the same dependency and cache guarantees as the engine (review 84af0cf,
specialists 04 and 10): ranges past 50,000 cells keep their edges, sheet-local names resolve per sheet, and a file
replaced with its modification time preserved is read afresh."""
import os

import openpyxl
import pytest
from openpyxl.workbook.defined_name import DefinedName

from cellprose import tools


@pytest.mark.parametrize("n", [49_999, 50_000, 50_001, 60_000])
def test_trace_keeps_edges_across_the_expansion_limit(tmp_path, n):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws[f"A{n}"] = 1, 2
    ws["B1"] = f"=SUM(A1:A{n})"
    p = tmp_path / "long.xlsx"
    wb.save(p)
    assert "Sheet!B1" in tools.trace(p, "Sheet!A1", dependents=True, compact=True)
    assert "Sheet!A1" in tools.trace(p, "Sheet!B1", compact=True)


def test_trace_resolves_sheet_local_names_on_their_own_sheet(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "East"
    wb.create_sheet("West")
    for i, s in enumerate(wb.worksheets):
        s["A1"], s["B1"] = i + 1, "=Rate*2"
        s.defined_names.add(DefinedName("Rate", attr_text=f"'{s.title}'!$A$1"))
    p = tmp_path / "names.xlsx"
    wb.save(p)
    assert "West!A1" in tools.trace(p, "West!B1", compact=True)
    assert "East!A1" in tools.trace(p, "East!B1", compact=True)


def test_read_range_sees_a_replacement_that_keeps_the_mtime(tmp_path):
    p = tmp_path / "s.xlsx"
    for price, t in [(11, 1_700_000_000), (22, 1_700_000_000)]:
        wb = openpyxl.Workbook()
        wb.active.append(["Price", price])
        wb.save(p)
        os.utime(p, (t, t))
        assert str(price) in tools.read_range(p, "Sheet!A1:B1")
