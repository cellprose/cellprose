"""The Cellprose engine: a parsed, queryable model of a workbook, and plan-and-execute question answering.

    model.py      WorkbookModel: values, formulas, the precedent/dependent graph, R1C1 patterns
    labels.py     row labels and column headers, for "row X, column Y" lookups
    engine.py     exact graph operations: precedents, dependents, typed numbers, impact
    lint.py       audits: overrides inside formula runs, broken patterns, literals, errors, empty references
    context.py    a question-aware Cellprose slice that fits a token budget
    execute.py    the operations a plan may call (value, calc, query, inputs, whatif, audit, ...)
    plan.py       plan-and-execute: one model call writes a JSON plan, this package runs it exactly
    store.py      content-addressed cache so a workbook is analysed once per file version
    providers.py  Anthropic and OpenAI adapters for `ask`

    ask(path, ["How much is revenue in 2027?"], "anthropic:claude-haiku-5-5")    -> Answer(s)
    run_operation(path, {"op": "query", ...})                                      -> result, no model call
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import execute, plan
from .model import WorkbookModel, load  # noqa: F401
from .store import prepare, snapshot  # noqa: F401

__all__ = ["ask", "run_operation", "load", "WorkbookModel", "Answers"]


@dataclass
class Answers:
    answers: dict[str, object]                 # question id -> answer (missing when the plan failed twice)
    questions: list[dict]
    rounds: int                                # model calls made (1, or 2 after a repair)
    input_tokens: int = 0
    output_tokens: int = 0
    trace: list[dict] = field(default_factory=list)   # every operation run, its result or error
    sources: dict[str, str] = field(default_factory=dict)   # question id -> "computed" (the engine ran an operation that read workbook cells), "literal" (it ran but read no cell, so the workbook is not evidence) or "model" (a direct answer the model wrote, not checked against the workbook)

    def __getitem__(self, i: int):
        return self.answers.get(self.questions[i]["id"])


def _model(path, cache_root=None) -> WorkbookModel:
    prepared, _ = prepare(path, cache_root)
    return prepared.model


def run_operation(path, op: dict, cache_root=None):
    """Run one engine operation on a workbook with no model call. Raises ValueError with the engine's message."""
    if isinstance(op, dict) and str(op.get("op", "")).lower() == "whatif":
        with snapshot(path, cache_root) as (_, model):
            res, err = execute.run(model, op)
    else:
        res, err = execute.run(_model(Path(path), cache_root), op)
    if err:
        raise ValueError(err)
    return res


def ask(path, questions, complete, budget: int = 6000, cache_root=None, strict: bool = False) -> Answers:
    """Answer questions about a workbook: ground them, send one small Cellprose slice, run the plan the model writes
    on the whole workbook, and make at most one repair call. `complete` is `providers.get_provider("anthropic:...")`
    or any `complete(system, prompt) -> object with .text`. `questions` are strings or {"id", "q", "kind"} dicts.
    `Answers.sources` says per question whether the answer was computed by the engine or written directly by the model.
    With strict=True only answers labelled "computed" are returned: a direct answer or an operation that read no workbook cell is refused (the model gets the repair round, and then the question stays unanswered)."""
    if callable(getattr(complete, "complete", None)):
        complete = complete.complete
    if isinstance(complete, str):
        from .providers import get_provider
        complete = get_provider(complete)
    qs = [q if isinstance(q, dict) else {"id": f"q{i + 1}", "q": q} for i, q in enumerate(questions)]
    with snapshot(path, cache_root) as (snap, model):
        out = plan.solve(complete, snap, model, qs, budget=budget, strict=strict)
    calls = out["calls"]
    return Answers(out["answers"], qs, out["rounds"], sum(getattr(c, "input_tokens", 0) or 0 for c in calls),
                   sum(getattr(c, "output_tokens", 0) or 0 for c in calls), out["trace"], out["sources"])
