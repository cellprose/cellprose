import json
from pathlib import Path
from types import SimpleNamespace

from llama_index.readers.cellprose import workbook_tools

BOOK = Path(__file__).resolve().parents[3] / "benchmarks" / "workbooks" / "01_sales_log.xlsx"


class PlanLLM:
    """Stands in for a LlamaIndex LLM: `chat` returns a fixed plan and records the messages."""

    def __init__(self, text):
        self.text, self.seen = text, []

    def chat(self, messages):
        self.seen.append(messages)
        return SimpleNamespace(message=SimpleNamespace(content=self.text), raw={"usage": {"input_tokens": 5}})


def test_without_an_llm_only_the_exact_tools():
    assert {t.metadata.name for t in workbook_tools(BOOK)} == {"query_table", "calculate", "audit_workbook"}


def test_exact_tools_run_with_no_llm():
    tools = {t.metadata.name: t for t in workbook_tools(BOOK)}
    assert float(tools["query_table"](table="Sales", agg="count").content) > 0
    assert float(tools["calculate"](expr="2*(3+4)").content) == 14


def test_ask_workbook_uses_the_llm_for_the_plan_only():
    llm = PlanLLM('{"q1": {"op": "query", "table": "Sales", "agg": "count"}}')
    tools = {t.metadata.name: t for t in workbook_tools(BOOK, llm=llm)}
    out = json.loads(tools["ask_workbook"](questions=["How many rows?"]).content)
    assert out["model_calls"] == 1 and float(out["answers"][0]) > 0
    assert [m.role.value for m in llm.seen[0]] == ["system", "user"]
