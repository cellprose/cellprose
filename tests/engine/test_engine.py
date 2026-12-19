"""Tests for cellprose.engine: graph, executor, slice, lint, store and plan-and-execute with a fake model. LibreOffice is
needed only for the recalculation tests."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

from cellprose import engine as _pkg
from cellprose.engine import engine, execute, lint
from cellprose.engine.context import addr_regex, focused
from cellprose.engine.labels import Labels
from cellprose.engine.model import load
from cellprose.engine.store import prepare

HAS_LO = shutil.which("soffice") is not None


@pytest.fixture()
def book(tmp_path):
    """A small model with a typed override, a pattern break and a hidden literal; values cached via LibreOffice when
    available, else written by hand so value tests still run."""
    wb = Workbook()
    a = wb.active
    a.title = "Inputs"
    a["A1"], a["B1"] = "Growth", 0.1
    a["A2"], a["B2"] = "Margin", 0.3
    p = wb.create_sheet("P L")
    p["A1"], p["B1"], p["C1"], p["D1"], p["E1"], p["F1"] = "Item", 2025, 2026, 2027, 2028, 2029
    p["A2"], p["B2"] = "Revenue", 100.0
    for c, prev in zip("CDEF", "BCDE"):
        p[f"{c}2"] = f"={prev}2*(1+Inputs!$B$1)"
    p["E2"] = 133.0                                   # override between formulas
    p["A3"] = "Profit"
    for c in "BCDEF":
        p[f"{c}3"] = f"={c}2*Inputs!$B$2"
    p["D3"] = "=D2*0.25"                              # hidden literal, breaks the row pattern
    t = wb.create_sheet("Orders")
    t.append(["Order", "Region", "Qty", "Amount"])
    for i, (r, q, amt) in enumerate([("North", 3, 30.0), ("South", 5, 50.0), ("North", 7, 70.0), ("East", 1, 10.0)]):
        t.append([f"SO-{100 + i}", r, q, amt])
    path = tmp_path / "book.xlsx"
    wb.save(path)
    if HAS_LO:
        from cellprose.recalc import recalc_copy
        out = recalc_copy(path)
        shutil.copy(out, path)
        shutil.rmtree(out.parent, ignore_errors=True)
    return path


def test_graph_and_engine(book):
    m = load(book)
    assert engine.precedents(m, "'P L'!C2") == ["Inputs!B1", "P L!B2"]
    assert "P L!F2" not in engine.dependents(m, "P L!B2", transitive=True)   # the typed E2 cuts the chain
    assert engine.typed_numbers(m, "'P L'!B2:F2") == ["P L!B2", "P L!E2"]


def test_calc_refuses_huge_integer_powers(book):
    m = load(book)
    assert execute.calc(m, "2^10") == 1024
    assert execute.calc(m, "2^-1") == 0.5
    assert execute.calc(m, "2^3^2") == 512
    for expr in ("9^9^9^9", "10^100000"):
        with pytest.raises(execute.OpError):
            execute.calc(m, expr)


def test_calc_refuses_power_function_and_string_repeat(book):
    m = load(book)
    assert execute.calc(m, "POWER(2, 10)") == 1024
    for expr in ("POWER(9, 99999999)", "POWER(10, 100000)", '"a" * 999999999', "10.0^1000"):
        with pytest.raises(execute.OpError):
            execute.calc(m, expr)


def test_lint_finds_planted_problems(book):
    m = load(book)
    found = {(f["kind"], f["cell"]) for f in lint.lint(m)}
    assert ("override", "P L!E2") in found
    assert ("literal", "P L!D3") in found
    assert ("inconsistent", "P L!D3") in found
    assert not any(k == "inconsistent" and c.startswith("P L!") and c.endswith("2") for k, c in found)


def test_execute_calc_and_query(book):
    m = load(book)
    assert execute.calc(m, "=SUM(Orders!D2:D5)/COUNT(Orders!D2:D5)") == pytest.approx(40.0)
    assert execute.calc(m, "Inputs!B1^2") == pytest.approx(0.01)
    assert execute.run(m, {"op": "query", "table": "Orders", "where": [["Region", "=", "north"]], "agg": "sum",
                           "column": "Amount"}) == (100.0, None)
    assert execute.run(m, {"op": "query", "table": "Orders", "where": [["Qty", ">", 2]], "agg": "count"}) == (3, None)
    assert execute.run(m, {"op": "query", "table": "Orders", "agg": "sum", "column": "Amount", "group_by": "Region",
                           "pick": "max"}) == ("North", None)
    assert execute.run(m, {"op": "query", "table": "Orders", "where": [["Order", "=", "SO-102"]], "agg": "address",
                           "column": "Amount"}) == ("Orders!D4", None)
    out, err = execute.run(m, {"op": "calc", "expr": "__import__('os')"})
    assert out is None and err


def test_execute_rejects_unsafe_and_unknown(book):
    m = load(book)
    for expr in ["open('x')", "Inputs!B1.__class__", "[1,2]"]:
        out, err = execute.run(m, {"op": "calc", "expr": expr})
        assert out is None and err


def test_addr_regex_prefers_real_sheet_names(book):
    m = load(book)
    rx = addr_regex(m)
    assert [x.group(1) for x in rx.finditer("Consider the cell 'P L'!C2 and Inputs!B1:B2.")] == ["'P L'!C2",
                                                                                                "Inputs!B1:B2"]



def test_focused_slice_whole_when_small(book):
    m = load(book)
    s = focused(book, m, ["What is profit in 2027?"], budget=6000)
    assert s.ranges == ["(whole workbook)"] and "Profit" in s.text


def test_store_hits_on_second_prepare(book, tmp_path):
    p1, t1 = prepare(book, tmp_path / "store")
    p2, t2 = prepare(book, tmp_path / "store")
    assert not t1["hit"] and t2["hit"] and p1.sha256 == p2.sha256


@pytest.mark.skipif(not HAS_LO, reason="LibreOffice not installed")
def test_whatif_reads_recalculated_value(book):
    m = load(book)
    v, err = execute.run(m, {"op": "whatif", "set": {"Inputs!B2": 0.5}, "read": "'P L'!B3"})
    assert err is None and v == pytest.approx(50.0)


class _Fake:
    """A model stand-in: returns the canned replies in order and records the prompts it was sent."""
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, system, prompt):
        self.prompts.append(prompt)
        from types import SimpleNamespace
        return SimpleNamespace(text=self.replies.pop(0), input_tokens=100, output_tokens=20)


def test_calc_refuses_names_and_calls_outside_the_whitelist(book):
    m = load(book)
    for bad in ("__import__('os').system('true')", "open('x')", "Inputs!B1 if 1 else 2", "[1,2][0]"):
        res, err = execute.run(m, {"op": "calc", "expr": bad})
        assert res is None and err, bad


def test_ask_one_call_runs_the_plan_exactly(book):
    fake = _Fake('{"q1": {"op": "query", "table": "Orders", "where": [["Region", "=", "North"]], "agg": "sum", '
                 '"column": "Amount"}, "q2": {"answer": "Revenue"}}')
    out = _pkg.ask(book, ["North total?", "Name the first row label of P L"], fake)
    assert out.answers == {"q1": 100.0, "q2": "Revenue"}
    assert out.rounds == 1 and len(fake.prompts) == 1
    assert (out.input_tokens, out.output_tokens) == (100, 20)
    assert out[0] == 100.0


def test_ask_says_which_answers_are_computed_and_which_the_model_wrote(book):
    fake = _Fake('{"q1": {"op": "query", "table": "Orders", "where": [["Region", "=", "North"]], "agg": "sum", '
                 '"column": "Amount"}, "q2": {"answer": 99}}')
    out = _pkg.ask(book, ["North total?", "Anything"], fake)
    assert out.sources == {"q1": "computed", "q2": "model"}


def test_ask_strict_refuses_a_direct_answer_and_accepts_the_repair(book):
    fake = _Fake('{"q1": {"answer": 99}}', '{"q1": {"op": "value", "cell": "Inputs!B1"}}')
    out = _pkg.ask(book, ["Growth?"], fake, strict=True)
    assert out.answers == {"q1": 0.1} and out.sources == {"q1": "computed"} and out.rounds == 2
    assert "strict mode" in fake.prompts[1]


def test_ask_strict_leaves_the_question_unanswered_when_the_model_keeps_guessing(book):
    fake = _Fake('{"q1": {"answer": 99}}', '{"q1": {"answer": 98}}')
    out = _pkg.ask(book, ["Growth?"], fake, strict=True)
    assert out.answers == {} and out.sources == {}


def test_ask_repairs_once_after_a_failed_operation(book):
    fake = _Fake('{"q1": {"op": "calc", "expr": "Nope!B1*2"}}', '{"q1": {"op": "calc", "expr": "Inputs!B1*2"}}')
    out = _pkg.ask(book, ["Twice the growth rate?"], fake)
    assert out.answers["q1"] == pytest.approx(0.2) and out.rounds == 2
    assert "engine:" in fake.prompts[1]


def test_ask_gives_up_after_the_repair_round(book):
    fake = _Fake('{"q1": {"op": "need", "ranges": ["Inputs!A1:B2"]}}', '{"q1": {"op": "value", "cell": "Inputs!Z99"}}')
    out = _pkg.ask(book, ["Anything"], fake)
    assert out.answers == {} and out.rounds == 2 and len(fake.prompts) == 2


def test_run_operation_raises_the_engine_message(book):
    assert _pkg.run_operation(book, {"op": "value", "cell": "Inputs!B1"}) == 0.1
    with pytest.raises(ValueError, match="empty"):
        _pkg.run_operation(book, {"op": "value", "cell": "Inputs!Z99"})


def test_cli_audit_and_ask_need_a_model_only_for_ask(book, capsys, monkeypatch):
    from cellprose.cli import main
    assert main(["audit", str(book)]) == 0
    out = capsys.readouterr()
    assert "P L!E2\toverride" in out.out and "finding(s)" in out.err
    fake = _Fake('{"q1": {"answer": 42}}')
    monkeypatch.setattr("cellprose.engine.providers.get_provider", lambda spec: fake)
    assert main(["ask", str(book), "What is it?", "--model", "anthropic:x", "--json"]) == 0
    assert '"q1": 42' in capsys.readouterr().out


# ---- audit F07: strict answers need workbook evidence --------------------------------------------------------
@pytest.mark.parametrize("plan", [
    '{"q1": {"op": "calc", "expr": "99"}}',                                  # literal only
    '{"q1": {"op": "calc", "expr": "(2+3)*19.8"}}',
    '{"q1": {"answer": 99}}',                                                # direct
    '{"q1": {"op": "value", "cell": "Inputs!Z99"}}',                         # no such cell
])
def test_strict_abstains_without_workbook_evidence(book, plan):
    out = _pkg.ask(book, ["Growth?"], _Fake(plan, plan), strict=True)
    assert out.answers == {} and out.sources == {}


def test_literal_calc_is_labelled_literal_not_computed_by_default(book):
    out = _pkg.ask(book, ["Growth?"], _Fake('{"q1": {"op": "calc", "expr": "99"}}'))
    assert out.answers == {"q1": 99} and out.sources == {"q1": "literal"}      # default behaviour kept, label made honest
    assert out.trace[0]["evidence_cells"] == 0


def test_mixed_sources_are_labelled_per_question(book):
    plan = ('{"q1": {"op": "value", "cell": "Inputs!B1"}, "q2": {"op": "calc", "expr": "Inputs!B1*2"},'
            ' "q3": {"op": "calc", "expr": "7"}, "q4": {"answer": 5}}')
    out = _pkg.ask(book, ["a", "b", "c", "d"], _Fake(plan))
    assert out.sources == {"q1": "computed", "q2": "computed", "q3": "literal", "q4": "model"}
    strict = _pkg.ask(book, ["a", "b", "c", "d"], _Fake(plan, "{}"), strict=True)
    assert strict.sources == {"q1": "computed", "q2": "computed"} and set(strict.answers) == {"q1", "q2"}
    assert out.trace[0]["evidence"] == ["Inputs!B1"]


def test_strict_refuses_an_uncached_cell_read(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active["A1"], wb.active["A2"] = 5, "=A1*2"             # A2 has no cached value
    p = tmp_path / "u.xlsx"
    wb.save(p)
    plan = '{"q1": {"op": "value", "cell": "Sheet!A2"}}'
    out = _pkg.ask(p, ["a"], _Fake(plan, plan), strict=True, cache_root=tmp_path / "c")
    assert out.answers == {} and "no cached value" in out.trace[0]["error"]
