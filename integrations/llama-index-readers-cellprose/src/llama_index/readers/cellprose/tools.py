"""LlamaIndex tools that answer questions about a workbook with Cellprose's engine (cellprose >= 0.4).

    from llama_index.readers.cellprose import workbook_tools
    tools = workbook_tools("model.xlsx", llm=llm)      # ask_workbook, query_table, calculate, audit_workbook
    tools = workbook_tools("model.xlsx")               # without an LLM: the three exact tools only

`ask_workbook` sends a small Cellprose slice to `llm` (any LlamaIndex LLM), which writes a plan of exact operations;
the engine runs it on the whole workbook. The other three need no model. The benchmark behind `ask`
(experiments/E45 in the cellprose repository) used the Anthropic and OpenAI SDKs directly, not LlamaIndex's wrappers.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from llama_index.core.tools import FunctionTool

__all__ = ["workbook_tools"]


def _complete(llm: Any):
    """Adapt a LlamaIndex LLM to the engine's `complete(system, prompt)`."""
    from llama_index.core.llms import ChatMessage

    def complete(system: str, prompt: str):
        resp = llm.chat([ChatMessage(role="system", content=system), ChatMessage(role="user", content=prompt)])
        usage = {}
        raw = getattr(resp, "raw", None)
        u = raw.get("usage") if isinstance(raw, dict) else getattr(raw, "usage", None)
        if u is not None:
            usage = u if isinstance(u, dict) else vars(u)
        return SimpleNamespace(text=resp.message.content or "",
                               input_tokens=usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0,
                               output_tokens=usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0)
    return complete


def workbook_tools(path: str | Path, llm: Any | None = None) -> list[FunctionTool]:
    """Tools bound to one workbook. Without `llm`, `ask_workbook` is left out."""
    from cellprose.engine import ask, run_operation
    path = str(path)

    def query_table(table: str, agg: str = "count", column: str | None = None, where: list[list[Any]] | None = None,
                    group_by: str | None = None, pick: str | None = None) -> str:
        """Filter and aggregate the rows of a table exactly. `table` is a sheet name or a range like Orders!A1:J3001
        whose first row holds the headers. `where` is [[header, op, value], ...] (op: = != > >= < <= contains).
        `agg`: sum, count, average, median, min, max, stdev, first, address or cells."""
        op = {"op": "query", "table": table, "agg": agg, "column": column, "where": where, "group_by": group_by,
              "pick": pick}
        return json.dumps(run_operation(path, op), default=str)

    def calculate(expr: str) -> str:
        """Evaluate arithmetic over cells and ranges exactly, e.g. (Sheet1!H9/Sheet1!D9)^(1/4)-1 or
        SUM(Sheet1!B2:B9). Cell references need the sheet name."""
        return json.dumps(run_operation(path, {"op": "calc", "expr": expr}), default=str)

    def audit_workbook(check: str = "override", sheet: str | None = None) -> str:
        """List cells the lint flags: override, inconsistent, literal, error or empty_ref."""
        return json.dumps(run_operation(path, {"op": "audit", "check": check, "sheet": sheet}), default=str)

    tools = [FunctionTool.from_defaults(fn=f) for f in (query_table, calculate, audit_workbook)]
    if llm is not None:
        complete = _complete(llm)

        def ask_workbook(questions: list[str]) -> str:
            """Answer questions about the workbook in one model call plus exact computation. Ask several at once."""
            res = ask(path, questions, complete)
            return json.dumps({"answers": [res.answers.get(q["id"]) for q in res.questions],
                               "model_calls": res.rounds}, default=str)

        tools.insert(0, FunctionTool.from_defaults(fn=ask_workbook))
    return tools
