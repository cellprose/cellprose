"""The MCP-side tools (cellprose.tools) have the same dependency and cache guarantees as the engine (review 84af0cf,
specialists 04 and 10; audit F05, F14): ranges past 50,000 cells keep their edges, sheet-local names resolve per
sheet, a file replaced with its modification time preserved is read afresh, reads never change later answers, and the
cache serves the bytes it is keyed by."""
import itertools
import os
import shutil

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


def _big(path, n=50_001):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["A5"], ws[f"A{n}"] = 1, 2, 3
    ws["C1"] = f"=SUM(A1:A{n})"
    ws["D1"] = "=C1*2"
    wb.save(path)


QUERIES = {
    "prec": lambda p: tools.trace(p, "Sheet!C1", compact=True).splitlines()[-1],
    "blank8": lambda p: tools.trace(p, "Sheet!A8", dependents=True, compact=True).splitlines()[-1],
    "blank9": lambda p: tools.trace(p, "Sheet!A9", dependents=True, compact=True).splitlines()[-1],
    "blank8t": lambda p: tools.trace(p, "Sheet!A8", dependents=True, transitive=True, compact=True).splitlines()[-1],
    "read": lambda p: tools.read_range(p, "Sheet!A6:A12"),
}


def test_large_range_answers_do_not_depend_on_call_order_or_cache_state(tmp_path):
    """Audit F05: a dependents call used to create cells in the cached worksheet, so precedents counted 3 cold and 4
    warm, and a blank cell had a dependent only until another blank cell had been asked about."""
    base = tmp_path / "base.xlsx"
    _big(base)
    expected = {}
    for k, q in QUERIES.items():                         # each answer on its own cold cache
        tools._PAIRS.clear()
        fresh = tmp_path / f"fresh-{k}.xlsx"
        shutil.copy(base, fresh)
        expected[k] = q(fresh)
    assert expected["prec"].startswith("3 direct precedents")
    assert "Sheet!C1" in expected["blank8"] and "Sheet!C1" in expected["blank9"]
    for order in itertools.permutations(QUERIES):
        tools._PAIRS.clear()
        p = tmp_path / "order.xlsx"
        shutil.copy(base, p)
        for k in order:
            assert QUERIES[k](p) == expected[k], (order, k)
        for k in order:                                    # and warm again
            assert QUERIES[k](p) == expected[k], (order, k, "warm")


def test_open_ended_reference_is_not_widened_by_earlier_lookups(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["A4"], ws["C1"] = 1, 2, "=SUM(A2:A10)"
    p = tmp_path / "clip.xlsx"
    wb.save(p)
    cold = (tools.trace(p, "Sheet!A8", dependents=True, compact=True), tools.trace(p, "Sheet!C1", compact=True))
    tools.read_range(p, "Sheet!A1:A10")                        # looking cells up must not change the sheet's extent
    assert (tools.trace(p, "Sheet!A8", dependents=True, compact=True), tools.trace(p, "Sheet!C1", compact=True)) == cold


def test_cache_serves_the_bytes_it_is_keyed_by(tmp_path, monkeypatch):
    """Audit F14: a file replaced between hashing and parsing used to cache workbook B under A's key, and restoring A's
    bytes then served B."""
    def book(price):
        wb = openpyxl.Workbook()
        wb.active.append(["Price", price])
        return wb
    a, b, p = tmp_path / "a.xlsx", tmp_path / "b.xlsx", tmp_path / "s.xlsx"
    book(11).save(a)
    book(22).save(b)
    shutil.copy(a, p)
    original = a.read_bytes()
    real = tools._digest
    def swapping(data):
        d = real(data)
        shutil.copy(b, p)                                      # the live file changes right after it was read
        return d
    monkeypatch.setattr(tools, "_digest", swapping)
    assert "11" in tools.read_range(p, "Sheet!A1:B1")          # the answer describes the bytes that were hashed
    monkeypatch.undo()
    p.write_bytes(original)                                    # restore A: must read A, not a B filed under A's key
    assert "11" in tools.read_range(p, "Sheet!A1:B1") and "22" not in tools.read_range(p, "Sheet!A1:B1")
