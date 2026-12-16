import json
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from langchain_cellprose import workbook_tools

BOOK = Path(__file__).resolve().parents[3] / "benchmarks" / "workbooks" / "01_sales_log.xlsx"


def test_without_a_model_only_the_exact_tools():
    names = {t.name for t in workbook_tools(BOOK)}
    assert names == {"query_table", "calculate", "audit_workbook"}


def test_exact_tools_run_with_no_model():
    tools = {t.name: t for t in workbook_tools(BOOK)}
    assert float(tools["query_table"].invoke({"table": "Sales", "agg": "count"})) > 0
    assert float(tools["calculate"].invoke({"expr": "2*(3+4)"})) == 14


def test_ask_workbook_uses_the_chat_model_for_the_plan_only():
    model = FakeListChatModel(responses=['{"q1": {"op": "query", "table": "Sales", "agg": "count"}}'])
    tools = {t.name: t for t in workbook_tools(BOOK, model=model)}
    out = json.loads(tools["ask_workbook"].invoke({"questions": ["How many rows?"]}))
    assert out["model_calls"] == 1 and float(out["answers"][0]) > 0
