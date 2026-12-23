"""Regressions for the independent review of the combined candidate."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import openpyxl
import pytest
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from cellprose import dumps, tools
from cellprose.cli import main
from cellprose.engine import ask, run_operation, store


def workbook(path, value=10):
    wb = openpyxl.Workbook()
    wb.active["A1"] = "Amount"
    wb.active["A2"] = value
    wb.save(path)
    return path


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_replacing_existing_outputs_preserves_private_mode(tmp_path):
    source = workbook(tmp_path / "source.xlsx")
    text, target = tmp_path / "out.sheet.md", tmp_path / "out.xlsx"
    text.write_text("old sidecar")
    target.write_bytes(b"old workbook")
    for path in (text, target):
        path.chmod(0o600)
    previous = os.umask(0o022)
    try:
        assert main(["encode", str(source), "-o", str(text), "--recalc", "never"]) == 0
        assert main(["decode", str(text), "-o", str(target), "--overwrite"]) == 0
    finally:
        os.umask(previous)
    assert text.stat().st_mode & 0o777 == target.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("op", [
    {"op": "calc", "expr": "SUM(Sheet!A2:A3)"},
    {"op": "query", "table": "Sheet!A1:A3", "column": "Amount"},
])
def test_uncached_data_table_is_not_silently_ignored(tmp_path, op):
    source = workbook(tmp_path / "data-table.xlsx")
    wb = openpyxl.load_workbook(source)
    wb.active["A3"] = DataTableFormula(ref="A3:B4", dt2D=True, r1="D1", r2="D2")
    wb.save(source)
    with pytest.warns(UserWarning, match="data-table"), pytest.raises(ValueError, match="no cached value"):
        run_operation(source, op, tmp_path / "cache")


def test_dependents_contain_empty_addresses_in_explicit_ranges(tmp_path):
    source = workbook(tmp_path / "trace.xlsx")
    wb = openpyxl.load_workbook(source)
    wb.active["B1"] = "=SUM(A1:A50001)"
    wb.save(source)
    assert run_operation(source, {"op": "dependents", "cell": "Sheet!A8"}, tmp_path / "cache") == ["Sheet!B1"]
    assert "Sheet!B1" in tools.trace(source, "Sheet!A8", dependents=True, compact=True)


def test_simultaneous_preparations_publish_separate_tempfiles(tmp_path, monkeypatch):
    source = workbook(tmp_path / "parallel.xlsx")
    ready = Barrier(2, timeout=20)
    serialize = store.pickle.dump

    def synchronized_dump(*args, **kwargs):
        ready.wait()
        return serialize(*args, **kwargs)

    monkeypatch.setattr(store.pickle, "dump", synchronized_dump)
    cache = tmp_path / "cache"
    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(store.prepare, source, cache) for _ in range(2)]
        assert [call.result()[0].model.values["Sheet!A2"] for call in calls] == [10, 10]
    assert len(list(cache.iterdir())) == 1


def test_ask_repairs_from_the_same_revision_and_recognizes_audit_evidence(tmp_path):
    source = workbook(tmp_path / "live.xlsx")
    wb = openpyxl.load_workbook(source)
    wb.active["B2"] = "#DIV/0!"
    wb.save(source)
    replacement = workbook(tmp_path / "replacement.xlsx", 20)
    calls = []

    def model(_, prompt):
        calls.append(prompt)
        if len(calls) == 1:
            replacement.replace(source)
            ops = {"q1": {"op": "need", "ranges": ["Sheet!A2"]}, "q2": {"op": "audit", "check": "error"}}
        else:
            assert "10" in prompt and "20" not in prompt
            ops = {"q1": {"op": "value", "cell": "Sheet!A2"}}
        return SimpleNamespace(text=json.dumps(ops))

    result = ask(source, ["Amount?", "Error cells?"], model, cache_root=tmp_path / "cache", strict=True)
    assert result.answers == {"q1": 10, "q2": ["Sheet!B2"]}
    assert result.sources == {"q1": "computed", "q2": "computed"}


def test_loose_formula_warns_even_when_another_region_elides_its_row(tmp_path):
    import xlsxwriter

    source = tmp_path / "compact.xlsx"
    with xlsxwriter.Workbook(source) as wb:
        sheet = wb.add_worksheet()
        for row in range(12):
            sheet.write_row(row, 0, [row, row + 1])
        sheet.write_formula("Z5", '="North  # 5"', None, "North  # 5")

    with pytest.warns(UserWarning, match="Sheet1!Z5"):
        assert "profile: compact" in dumps(source, max_rows=6, recalc="never")


def test_array_owner_with_normalized_formula_warns(tmp_path):
    source = workbook(tmp_path / "array.xlsx")
    wb = openpyxl.load_workbook(source)
    wb.active["Z5"] = ArrayFormula("Z5:Z6", "=SUM(1,2)\n")
    wb.save(source)
    with pytest.warns(UserWarning, match="Sheet!Z5"):
        dumps(source, recalc="never")


def test_operations_refuse_ranges_above_the_cell_budget(tmp_path, monkeypatch):
    from cellprose.engine import engine

    source = workbook(tmp_path / "budget.xlsx")
    cache = tmp_path / "cache"
    monkeypatch.setattr(engine, "MAX_OPERATION_CELLS", 4, raising=False)
    assert run_operation(source, {"op": "calc", "expr": "SUM(Sheet!A2:A5)"}, cache) == 10
    for op in (
        {"op": "calc", "expr": "SUM(Sheet!A2:A6)"},
        {"op": "calc", "expr": "SUM(Sheet!A2:A4)+SUM(Sheet!A2:A4)"},
        {"op": "query", "table": "Sheet!A1:A5", "column": "Amount"},
        {"op": "typed", "range": "Sheet!A1:A5"},
    ):
        with pytest.raises(ValueError, match="cell budget"):
            run_operation(source, op, cache)


def test_index_budget_preserves_dependents_without_expanding_all_edges(tmp_path, monkeypatch):
    from cellprose.engine import model

    source = workbook(tmp_path / "trace-budget.xlsx")
    wb = openpyxl.load_workbook(source)
    wb.active["B1"] = "=SUM(A1:A3)"
    wb.active["B2"] = "=SUM(A2:A4)"
    wb.save(source)
    monkeypatch.setattr(model, "MAX_INDEX_EDGES", 3, raising=False)
    monkeypatch.setattr(tools, "MAX_INDEX_EDGES", 3, raising=False)
    m = model.load(source)
    assert len(m.dependents_index) == 3
    assert m.dependents("Sheet!A4") == {"Sheet!B2"}
    idx = tools._dependents_index(wb)
    assert len(idx.small) == 3
    assert idx.get("Sheet!A4") == {"Sheet!B2"}


@pytest.mark.parametrize("backend", ["engine", "tools"])
def test_running_balance_keeps_single_cell_edges_in_direct_index(tmp_path, monkeypatch, backend):
    from cellprose.engine import model

    wb = openpyxl.Workbook()
    last_row = 86_001
    assert 3 * (last_row - 1) > max(model.MAX_INDEX_EDGES, tools.MAX_INDEX_EDGES)
    for row in range(2, last_row + 1):
        wb.active[f"C{row}"] = f"=C{row - 1}+A{row}-B{row}"

    if backend == "engine":
        source = tmp_path / "balance.xlsx"
        wb.save(source)
        m = model.load(source)
        assert len(m.dependents_index) == 3 * (last_row - 1)
        assert m._big_refs == []
        reached = m.dependents("Sheet!C1", transitive=True)
        assert len(reached) == last_row - 1
        assert f"Sheet!C{last_row}" in reached
    else:
        # Supply the cached dimensions that the production workbook loader sets.
        wb._cellprose_dims = {"Sheet": (last_row, 3)}
        idx = tools._pair_index(wb)
        assert len(idx.small) == 3 * (last_row - 1)
        assert idx.big == []
        monkeypatch.setattr(tools, "_load", lambda path: (wb, wb))
        report = tools.trace("balance.xlsx", "Sheet!C1", dependents=True, transitive=True, compact=True)
        assert report.splitlines()[1] == f"{last_row - 1} cells that depend on it: Sheet!C2:C{last_row}"


def test_strict_ask_requires_numeric_evidence_for_calculations(tmp_path):
    source = workbook(tmp_path / "blank-and-zero.xlsx", value=0)
    ops = {
        "q1": {"op": "calc", "expr": "99+SUM(Sheet!B1:B2)"},
        "q2": {"op": "calc", "expr": "99+SUM(Sheet!A2:A3)"},
    }

    def complete(_, prompt):
        return SimpleNamespace(text=json.dumps(ops))

    questions = ["Blank-only calculated total?", "Total including the stored zero?"]
    result = ask(source, questions, complete, cache_root=tmp_path / "cache")
    assert result.answers == {"q1": 99, "q2": 99}
    assert result.sources == {"q1": "literal", "q2": "computed"}
    assert {step["q"]: step["evidence"] for step in result.trace} == {"q1": [], "q2": ["Sheet!A2"]}

    strict = ask(source, questions, complete, cache_root=tmp_path / "cache", strict=True)
    assert strict.answers == {"q2": 99}
    assert strict.sources == {"q2": "computed"}
