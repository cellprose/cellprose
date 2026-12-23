"""End-to-end test: start the MCP server over stdio and call each tool like an agent would."""
import os
import shutil
import sys
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from cellprose.recalc import soffice

BENCH = Path(__file__).parent.parent / "benchmarks" / "workbooks"


def _text(result) -> str:
    return "".join(getattr(c, "text", "") for c in result.content)


async def _session_run(fn, env=None):
    params = StdioServerParameters(command=sys.executable, args=["-m", "cellprose.mcp_server"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(session)


def test_tools_listed():
    async def fn(s):
        tools = await s.list_tools()
        return {t.name for t in tools.tools}
    assert anyio.run(_session_run, fn) == {"list_sheets", "index_workbook", "read_ranges", "read_workbook", "write_cells", "outline_workbook", "find_cells", "trace_cell", "whatif", "query_table", "calculate", "audit_workbook", "ask_workbook", "workbook_slice", "run_plan"}


def test_list_and_read(tmp_path):
    book = tmp_path / "model.xlsx"
    shutil.copy(BENCH / "05_multisheet_model.xlsx", book)

    async def fn(s):
        listing = _text(await s.call_tool("list_sheets", {"path": str(book)}))
        sheet = _text(await s.call_tool("read_workbook", {"path": str(book), "sheet": "Summary"}))
        return listing, sheet
    listing, sheet = anyio.run(_session_run, fn)
    assert "4 sheet(s)" in listing and "Summary" in listing
    assert sheet.startswith("---\ncellprose: 0.4\nprofile: subset\n")
    assert "# Sheet: Summary" in sheet and "# Sheet: Inputs" not in sheet
    assert "B2:D2 = Revenue!B5" in sheet


def test_read_elides_long_blocks(tmp_path):
    book = tmp_path / "sales.xlsx"
    shutil.copy(BENCH / "01_sales_log.xlsx", book)

    async def fn(s):
        return _text(await s.call_tool("read_workbook", {"path": str(book), "max_rows": 20}))
    text = anyio.run(_session_run, fn)
    assert "profile: compact" in text and "```elided" in text
    assert "H2:H151 = F2*G2" in text  # formulas still cover every row


@pytest.mark.skipif(soffice() is None, reason="LibreOffice not installed")
def test_write_reports_impact(tmp_path):
    book = tmp_path / "pnl.xlsx"
    shutil.copy(BENCH / "03_pnl_quarterly.xlsx", book)

    async def fn(s):
        return _text(await s.call_tool("write_cells", {"path": str(book),
                                                        "edits": [{"cell": "P&L!B15", "value": 20000}]}))
    out = anyio.run(_session_run, fn)
    assert (tmp_path / "pnl.edited.xlsx").exists()
    assert "P&L!B7: 18000 -> 20000" in out  # Opex Q1 follows the named input
    assert "P&L!F8" in out                   # full-year EBITDA changed
    assert "P&L!F4" not in out               # revenue did not


@pytest.mark.skipif(soffice() is None, reason="LibreOffice not installed")
def test_whatif_does_not_modify(tmp_path):
    book = tmp_path / "pnl.xlsx"
    shutil.copy(BENCH / "03_pnl_quarterly.xlsx", book)
    before = book.read_bytes()

    async def fn(s):
        return _text(await s.call_tool("whatif", {"path": str(book), "cell": "P&L!B15", "value": 20000}))
    out = anyio.run(_session_run, fn)
    assert "15 other cells change value: P&L!B7:F9" in out
    assert book.read_bytes() == before


def test_whatif_rejects_value_and_factor_together(tmp_path):
    book = tmp_path / "pnl.xlsx"
    shutil.copy(BENCH / "03_pnl_quarterly.xlsx", book)

    async def fn(s):
        return await s.call_tool("whatif", {"path": str(book), "cell": "P&L!B15", "value": 5, "factor": 2})
    result = anyio.run(_session_run, fn)
    assert getattr(result, "is_error", None) or getattr(result, "isError", False)
    assert "exactly one" in _text(result)


@pytest.mark.skipif(os.path.exists("/Applications/LibreOffice.app"), reason="soffice is found outside PATH on macOS")
def test_whatif_reports_missing_libreoffice(tmp_path):
    book = tmp_path / "pnl.xlsx"
    shutil.copy(BENCH / "03_pnl_quarterly.xlsx", book)
    env = {"PATH": "/nonexistent"}

    async def fn(s):
        return await s.call_tool("whatif", {"path": str(book), "cell": "P&L!B15", "value": 1})
    result = anyio.run(_session_run, fn, env)
    assert getattr(result, "is_error", None) or getattr(result, "isError", False)
    assert "LibreOffice" in _text(result)


def test_root_restriction(tmp_path):
    book = tmp_path / "pnl.xlsx"
    shutil.copy(BENCH / "03_pnl_quarterly.xlsx", book)
    env = {"CELLPROSE_ROOT": str(tmp_path / "elsewhere"), "PATH": "/usr/bin:/bin"}

    async def fn(s):
        return await s.call_tool("read_workbook", {"path": str(book)})
    result = anyio.run(_session_run, fn, env)
    assert getattr(result, "is_error", None) or getattr(result, "isError", False)
    assert "outside CELLPROSE_ROOT" in _text(result)


def test_lean_kit_matches_the_benchmarked_tools(tmp_path):
    """index_workbook, read_ranges and trace_cell return what the benchmark's lean arm saw (benchmarks/runner/agent.py)."""
    from cellprose import tools
    book = tmp_path / "model.xlsx"
    shutil.copy(BENCH / "05_multisheet_model.xlsx", book)

    async def fn(s):
        idx = _text(await s.call_tool("index_workbook", {"path": str(book)}))
        rng = _text(await s.call_tool("read_ranges", {"path": str(book), "ranges": ["Summary!A1:D3", "Inputs!A1:B2"]}))
        tr = _text(await s.call_tool("trace_cell", {"path": str(book), "cell": "Summary!B2"}))
        bad = await s.call_tool("read_ranges", {"path": str(book), "ranges": []})
        return idx, rng, tr, bad
    idx, rng, tr, bad = anyio.run(_session_run, fn)
    assert idx == tools.index(book).replace("read_range", "read_ranges")
    assert rng == tools.read_ranges(book, ["Summary!A1:D3", "Inputs!A1:B2"])
    assert "# Sheet: Summary" in rng and "# Sheet: Inputs" in rng and "```formats" not in rng
    assert tr == tools.trace(book, "Summary!B2", compact=True)
    assert getattr(bad, "is_error", None) or getattr(bad, "isError", False)


def test_exact_tools_need_no_model(tmp_path):
    book = tmp_path / "sales.xlsx"
    shutil.copy(BENCH / "01_sales_log.xlsx", book)

    async def fn(s):
        n = _text(await s.call_tool("query_table", {"path": str(book), "table": "Sales", "agg": "count"}))
        a = _text(await s.call_tool("audit_workbook", {"path": str(book)}))
        c = _text(await s.call_tool("calculate", {"path": str(book), "expr": "1+2*3"}))
        return n, a, c
    n, a, c = anyio.run(_session_run, fn)
    assert float(n) > 0 and "override:" in a and float(c) == 7


def test_workbook_slice_is_what_ask_sends(tmp_path):
    from cellprose.engine import _model
    from cellprose.engine.context import focused
    book = tmp_path / "model.xlsx"
    shutil.copy(BENCH / "05_multisheet_model.xlsx", book)
    qs = ["What is total revenue in the Summary sheet?", "Which inputs drive Summary!B2?"]

    async def fn(s):
        text = _text(await s.call_tool("workbook_slice", {"path": str(book), "questions": qs}))
        empty = await s.call_tool("workbook_slice", {"path": str(book), "questions": []})
        return text, empty
    text, empty = anyio.run(_session_run, fn)
    assert "# Sheet: Summary" in text and "# Sheet: Inputs" in text
    assert text == focused(book, _model(book), qs, budget=6000).text
    assert getattr(empty, "is_error", None) or getattr(empty, "isError", False)


def test_run_plan_is_exact_and_reports_errors_per_operation(tmp_path):
    import json
    import openpyxl
    book = tmp_path / "sales.xlsx"
    shutil.copy(BENCH / "01_sales_log.xlsx", book)
    ws = openpyxl.load_workbook(book, data_only=True)["Sales"]
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    west_units = sum(r[5] for r in rows if r[2] == "West" and isinstance(r[5], (int, float)))
    plan = {"q1": {"op": "value", "cell": "Sales!F2"},
            "q2": {"op": "calc", "expr": "Sales!F2*Sales!G2"},
            "q3": {"op": "query", "table": "Sales", "where": [["Region", "=", "West"]], "agg": "sum", "column": "Units"},
            "q4": {"op": "value", "cell": "Nowhere!A1"},
            "q5": "not an operation"}

    async def fn(s):
        return _text(await s.call_tool("run_plan", {"path": str(book), "plan": plan}))
    out = json.loads(anyio.run(_session_run, fn))
    assert set(out) == set(plan)
    assert out["q1"] == rows[0][5]
    assert out["q2"] == rows[0][5] * rows[0][6]
    assert out["q3"] == west_units
    assert set(out["q4"]) == {"error"} and set(out["q5"]) == {"error"}


def test_run_plan_caps_the_operation_count(tmp_path):
    from cellprose.mcp_server import MAX_PLAN_OPS
    book = tmp_path / "sales.xlsx"
    shutil.copy(BENCH / "01_sales_log.xlsx", book)
    plan = {f"q{i}": {"op": "calc", "expr": "1+1"} for i in range(MAX_PLAN_OPS + 1)}

    async def fn(s):
        ok = _text(await s.call_tool("run_plan", {"path": str(book), "plan": dict(list(plan.items())[:MAX_PLAN_OPS])}))
        over = await s.call_tool("run_plan", {"path": str(book), "plan": plan})
        return ok, over
    ok, over = anyio.run(_session_run, fn)
    assert ok.count('"q') == MAX_PLAN_OPS
    assert getattr(over, "is_error", None) or getattr(over, "isError", False)
    assert f"At most {MAX_PLAN_OPS}" in _text(over)


def test_run_plan_refuses_a_workbook_that_changed_since_the_slice(tmp_path):
    import json
    import openpyxl
    book = tmp_path / "s.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = 5
    wb.save(book)
    plan = {"q1": {"op": "value", "cell": "Sheet!A1"}}

    async def fn(s):
        sl = _text(await s.call_tool("workbook_slice", {"path": str(book), "questions": ["A1?"], "with_revision": True}))
        rev = sl.splitlines()[0].split()[1]
        ok = _text(await s.call_tool("run_plan", {"path": str(book), "plan": plan, "revision": rev}))
        wb2 = openpyxl.Workbook()
        wb2.active["A1"] = 6
        wb2.save(book)
        stale = await s.call_tool("run_plan", {"path": str(book), "plan": plan, "revision": rev})
        return rev, ok, stale
    rev, ok, stale = anyio.run(_session_run, fn)
    assert json.loads(ok) == {"_revision": rev, "q1": 5}
    assert getattr(stale, "is_error", None) or getattr(stale, "isError", False)
    assert "changed since the slice" in str(_text(stale))
