"""Plan-and-execute: the model reads a small question-aware slice of the workbook and, for each question, writes either
its answer or one engine operation (cpx.execute) that computes the answer exactly on the whole workbook.

    solve(complete, path, m, questions) -> {"answers", "calls", "trace", "rounds", "slice_tokens"}

`complete(system, prompt)` is any callable that returns an object with a `.text` attribute (see providers.py).
A question is a dict {"id": "q1", "q": "text", "kind": "value" | "list"}; `kind` is optional.

Round 1 is one call. Questions whose operation failed, or that asked for more cells ({"op": "need"}), get one repair
call (round 2) with the error messages and the requested cells; nothing else is retried. So a workbook costs one call,
or two when the first plan was incomplete, and the model never re-reads a growing tool transcript.
"""
from __future__ import annotations

import json
import time

from . import execute
from .context import focused, tokens

SYSTEM = ("You answer questions about a spreadsheet workbook. You see part of it in Cellprose format, and a spreadsheet "
          "engine that holds the whole workbook carries out the operations you write, exactly. "
          "Reply with a single JSON object and nothing else.")

FORMAT_NOTE = (
    "Cellprose format: an index lists every sheet and its regions (rectangles of non-empty cells). Each region shown "
    "is a table whose header row gives column letters and whose first column gives row numbers; a ```formulas block "
    "after it lists formulas as fill ranges (`B4:E4 = B2*B3` means every cell of B4:E4 holds that formula, shifted "
    "like a copied Excel formula). Numbers shown for formulas are their computed values.")

OPS = """For each question give an object, either your answer or one operation for the engine:
  {"answer": X}                                         X as the rules below require
  {"op": "value", "cell": "Sheet!B5"}                   the value of one cell
  {"op": "calc", "expr": "(Sheet!H9/Sheet!D9)^(1/4)-1"} arithmetic over cells and ranges: + - * / ^ and SUM AVERAGE
                                                        MIN MAX COUNT MEDIAN STDEV ABS ROUND SQRT POWER LN EXP PRODUCT
  {"op": "query", "table": "Sheet" or "Sheet!A1:J900", "where": [["Header", "=", "x"], ["Qty", ">", 10]],
   "agg": "sum|count|average|median|min|max|stdev|first|address|cells", "column": "Header",
   "group_by": "Header", "pick": "max|min"}             rows of a table whose first row holds the headers, filtered
                                                        (=, !=, >, >=, <, <=, contains), then one column aggregated;
                                                        first/address give the value/cell of the first matching row;
                                                        with group_by and pick: the group label with the max/min total
  {"op": "precedents", "cell": "Sheet!B5"}              cells its formula reads directly
  {"op": "inputs", "cell": "Sheet!B5", "sheet": "S"}    typed-in numbers it depends on, directly or through other
                                                        formulas (sheet is optional: only inputs on that sheet)
  {"op": "dependents", "cell": "Sheet!B5", "transitive": true}   cells that depend on it
  {"op": "typed", "range": "Sheet!B2:F9"}               cells of the range holding typed-in numbers, not formulas
  {"op": "whatif", "set": {"Sheet!B5": 0.09}, "read": "Sheet!C12"}   recalculate the workbook with new inputs and
                                                        read a cell; or "changed": true instead of "read" to list
                                                        every other cell whose value changes
  {"op": "audit", "sheet": "S", "check": "override|inconsistent|literal|error|empty_ref"}   cells the auditor flags:
                                                        typed numbers inside runs of formulas, formulas that break
                                                        their row's or column's pattern, formulas with hard-coded
                                                        constants, error roots, references to empty cells
  {"op": "need", "ranges": ["Sheet!A1:F40"], "find": ["text"]}   when the cells you need are not shown: you will be
                                                        called once more with them
Use the engine for anything that needs more than one or two numbers: arithmetic, aggregation, counting, tracing
formulas, recalculation. Cell references are always qualified with the sheet name ('My Sheet'!B5 when it has spaces).
An operation's result is your answer to that question, so choose the one that returns exactly what is asked."""

RULES = ("Rules for answers:\n"
         "- Cell addresses use A1 notation qualified with the sheet name, e.g. Sheet1!B5.\n"
         "- For list questions, return a JSON array of cell addresses; ranges like Sheet1!B2:B9 are allowed. "
         "Return [] if there are none.\n"
         "- For value questions, return a number without units, thousands separators or % signs (rates and shares "
         "as decimals, 0.05 for 5%), or a short string (a name or label exactly as it appears in the workbook).\n"
         "- If the workbook does not give enough information, give your best guess.")


def question_lines(qs) -> str:
    return "\n".join(f"{q['id']} ({q['kind']}): {q['q']}" if q.get("kind") else f"{q['id']}: {q['q']}" for q in qs)


def round1_prompt(slice_text: str, qs) -> str:
    return (f"<workbook format=\"Cellprose\">\n{slice_text}\n</workbook>\n\n{FORMAT_NOTE}\n\n{OPS}\n\n{RULES}\n\n"
            f"Questions:\n{question_lines(qs)}\n\n"
            'Return JSON like {"q1": {"answer": 12.5}, "q2": {"op": "calc", "expr": "..."}} with every question id.')


def _head(q) -> str:
    return f"{q['id']} ({q['kind']})" if q.get("kind") else q["id"]


def round2_prompt(slice_text: str, extra: str, qs, notes: dict) -> str:
    lines = "\n".join(f"{_head(q)}: {q['q']}\n   your plan: {json.dumps(notes[q['id']][0])[:400]}\n"
                      f"   engine: {notes[q['id']][1]}" for q in qs)
    return (f"<workbook format=\"Cellprose\">\n{slice_text}\n</workbook>\n\n"
            + (f"More cells, as asked:\n<cells>\n{extra}\n</cells>\n\n" if extra else "")
            + f"{FORMAT_NOTE}\n\n{OPS}\n\n{RULES}\n\nThese questions still need an answer. Your earlier plan and what the "
            f"engine said:\n{lines}\n\nThis is the last round: give an answer or an operation that will work (no "
            '"need"). Return JSON like {"q3": {"answer": ...}} for exactly these question ids.')


def parse(text: str) -> dict:
    dec = json.JSONDecoder()
    best, i = {}, 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return best
        try:
            obj, end = dec.raw_decode(text, i)
            if isinstance(obj, dict) and any(str(k).startswith("q") for k in obj):
                best = obj
            i = end
        except json.JSONDecodeError:
            i += 1


def _extra_cells(path, m, need: dict) -> str:
    from ..tools import find, read_ranges
    out = []
    rngs = [str(r) for r in (need.get("ranges") or [])][:8]
    if rngs:
        try:
            out.append(read_ranges(path, rngs))
        except Exception as e:      # noqa: BLE001
            out.append(f"(could not read {rngs}: {e})")
    for t in [str(x) for x in (need.get("find") or [])][:4]:
        try:
            out.append(find(path, t))
        except Exception as e:      # noqa: BLE001
            out.append(f"(find {t!r} failed: {e})")
    return "\n".join(out)


def _check(q, result):
    """A cheap validation of an executed result against the question's kind: an address must name a non-empty cell, a
    list must be a list, a value must not be a list or dict. Returns an error message or None."""
    k = q.get("kind")
    if k == "list" and not isinstance(result, (list, str)):
        return f"a list of cells is expected, the result was {json.dumps(result, default=str)[:120]}"
    if k == "value" and isinstance(result, (list, dict)):
        return f"one value is expected, the result was {json.dumps(result, default=str)[:120]}"
    return None


_DIRECT_ERROR = "a direct answer is not accepted in strict mode; run an operation on the workbook (value, calc, query, ...)"
_LITERAL_ERROR = "this operation read no workbook cell, so it is not evidence; strict mode needs an operation that reads the workbook"


def _source(op, used: set, out, err) -> str:
    """Where an answer came from: "model" (a direct answer, unchecked), "literal" (the engine ran it, but it read no
    workbook cell, e.g. calc 99 or 2+2) or "computed" (it read at least one workbook cell and the result is known)."""
    if execute.is_direct(op):
        return "model"
    return "computed" if used and out is not None and not err else "literal"


def _strict_error(kind: str) -> str | None:
    return {"model": _DIRECT_ERROR, "literal": _LITERAL_ERROR}.get(kind)


def solve(complete, path, m, qs, budget: int = 6000, max_rounds: int = 2, strict: bool = False) -> dict:
    t0 = time.perf_counter()
    sl = focused(path, m, [q["q"] for q in qs], budget=budget)
    slice_s = time.perf_counter() - t0
    calls, trace = [], []
    answers, pending, sources = {}, {}, {}
    res = complete(SYSTEM, round1_prompt(sl.text, qs))
    calls.append(res)
    plan = parse(res.text)
    for q in qs:
        op = plan.get(q["id"])
        if op is None:
            pending[q["id"]] = (None, "no plan was given")
            continue
        used: set = set()
        out, err = execute.run(m, op, used)
        kind = _source(op, used, out, err)
        err = err or (_strict_error(kind) if strict else None)
        err = err or (None if out is None else _check(q, out))
        trace.append({"round": 1, "q": q["id"], "op": json.dumps(op, default=str)[:300],
                      "result": json.dumps(out, default=str)[:200], "error": err, "source": kind,
                      "evidence": sorted(used)[:20], "evidence_cells": len(used)})
        if err:
            pending[q["id"]] = (op, err)
        else:
            answers[q["id"]] = out
            sources[q["id"]] = kind
    rounds = 1
    if pending and max_rounds > 1:
        need = {"ranges": [], "find": []}
        for op, err in pending.values():
            if isinstance(op, dict) and str(op.get("op")) == "need":
                need["ranges"] += op.get("ranges") or []
                need["find"] += op.get("find") or []
        extra = _extra_cells(path, m, need) if (need["ranges"] or need["find"]) else ""
        todo = [q for q in qs if q["id"] in pending]
        notes = {k: (v[0], "you asked for more cells; they are shown above" if v[1] == "need" else v[1])
                 for k, v in pending.items()}
        res2 = complete(SYSTEM, round2_prompt(sl.text, extra, todo, notes))
        calls.append(res2)
        rounds = 2
        plan2 = parse(res2.text)
        for q in todo:
            op = plan2.get(q["id"])
            if op is None:
                continue
            used = set()
            out, err = execute.run(m, op, used)
            kind = _source(op, used, out, err)
            err = err or (_strict_error(kind) if strict else None)
            err = err or (None if out is None else _check(q, out))
            trace.append({"round": 2, "q": q["id"], "op": json.dumps(op, default=str)[:300],
                          "result": json.dumps(out, default=str)[:200], "error": err, "source": kind,
                          "evidence": sorted(used)[:20], "evidence_cells": len(used)})
            if not err:
                answers[q["id"]] = out
                sources[q["id"]] = kind
    return {"answers": answers, "sources": sources, "calls": calls, "trace": trace, "rounds": rounds, "slice_tokens": sl.tokens,
            "slice_seconds": slice_s, "engine_seconds": time.perf_counter() - t0 - slice_s}
