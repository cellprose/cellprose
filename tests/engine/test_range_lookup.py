"""Dependents of cells read through ranges that the edge budget leaves unexpanded, and through array formulas."""
import random

import openpyxl
import pytest
from openpyxl.worksheet.formula import ArrayFormula

from cellprose import tools
from cellprose.engine import execute, lint, model, run_operation


def _save(tmp_path, wb, name="book.xlsx"):
    p = tmp_path / name
    wb.save(p)
    return p


def test_rect_index_agrees_with_a_full_scan():
    rng = random.Random(7)
    index, rects = tools.RectIndex(), []
    for i in range(400):
        c1, r1 = rng.randint(1, 40), rng.randint(1, 300)
        rect = (rng.choice("AB"), c1, r1, c1 + rng.choice((0, 1, 3, 4, 30)), r1 + rng.choice((0, 1, 2, 7, 8, 200)))
        rects.append((*rect, i))
        index.add(*rect, i)
    for sheet in "ABC":
        for r in range(1, 510, 3):
            for c in range(1, 72):
                want = [i for s, c1, r1, c2, r2, i in rects if s == sheet and r1 <= r <= r2 and c1 <= c <= c2]
                assert sorted(index.at(sheet, r, c)) == want       # each rectangle once, none missed


def test_a_lookup_tests_only_nearby_rectangles():
    index = tools.RectIndex()
    for r in range(1, 50_001):
        index.add("S", 1, r, 4, r, r)
    index.add("S", 1, 1, 2, 60_000, "tall")
    blocks = [b.get((25_000 >> rb, 2 >> cb), ()) for (rb, cb), b in index._grids["S"].items()]
    assert sum(map(len, blocks)) <= 2                              # not 50,001
    assert set(index.at("S", 25_000, 2)) == {25_000, "tall"}


@pytest.mark.parametrize("backend", ["engine", "tools"])
def test_running_total_over_row_ranges_past_the_budget(tmp_path, monkeypatch, backend):
    """E2 = E1+SUM(A2:D2), filled down: small ranges, more of them than the edge budget holds."""
    last = 86_001
    tested = [0]
    lookup = tools.RectIndex.at

    def counted(self, sheet, r, c):
        tested[0] += sum(len(b.get((r >> rb, c >> cb), ())) for (rb, cb), b in self._grids.get(sheet, {}).items())
        return lookup(self, sheet, r, c)
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in range(2, last + 1):
        ws[f"E{r}"] = f"=E{r - 1}+SUM(A{r}:D{r})"
    if backend == "engine":
        m = model.load(_save(tmp_path, wb))
        m.dependents_index
        monkeypatch.setattr(tools.RectIndex, "at", counted)
        assert len(m._big_refs) > 20_000
        reached = m.dependents("Sheet!E1", transitive=True)
        assert len(reached) == last - 1 and f"Sheet!E{last}" in reached
        assert m.dependents(f"Sheet!B{last}") == {f"Sheet!E{last}"}
    else:
        wb._cellprose_dims = {"Sheet": (last, 5)}
        idx = tools._pair_index(wb)
        monkeypatch.setattr(tools.RectIndex, "at", counted)
        assert len(idx.big) > 20_000
        monkeypatch.setattr(tools, "_load", lambda path: (wb, wb))
        report = tools.trace("b.xlsx", "Sheet!E1", dependents=True, transitive=True, compact=True)
        assert report.splitlines()[1] == f"{last - 1} cells that depend on it: Sheet!E2:E{last}"
        assert idx.get(f"Sheet!B{last}") == {f"Sheet!E{last}"}
    assert tested[0] <= 4 * last                                   # work grows with the cells reached, not cells x ranges


def test_inputs_read_only_through_unexpanded_ranges_are_not_unused(tmp_path, monkeypatch):
    wb = openpyxl.Workbook()
    wb.active["A1"], wb.active["A2"], wb.active["A4"], wb.active["B1"] = 1, 2, 3, "=SUM(A1:A2)"
    wb.active["B4"] = "=1+1"
    monkeypatch.setattr(model, "MAX_INDEX_EDGES", 0)
    m = model.load(_save(tmp_path, wb))
    assert [f["cell"] for f in lint.unused_inputs(m)] == ["Sheet!A4"]
    assert m.is_read("Sheet!A1") and not m.is_read("Sheet!A4")


def _array_book(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    for r in (1, 2, 3):
        ws[f"A{r}"] = r
        ws[f"B{r}"] = 2 * r                     # the cached results of the array's other cells
    ws["B1"] = ArrayFormula("B1:B3", "=A1:A3*2")
    ws["C1"] = "=B3+1"                          # reads a cell of the array that holds no formula itself
    return _save(tmp_path, wb)


@pytest.mark.parametrize("budget", [250_000, 0])
def test_tracing_follows_array_formulas(tmp_path, monkeypatch, budget):
    monkeypatch.setattr(model, "MAX_INDEX_EDGES", budget)
    monkeypatch.setattr(tools, "MAX_INDEX_EDGES", budget)
    tools._PAIRS.clear()
    p, cache = _array_book(tmp_path), tmp_path / "cache"

    def op(**kw):
        return run_operation(p, kw, cache)
    assert op(op="inputs", cell="S!C1") == ["S!A1", "S!A2", "S!A3"]
    assert op(op="precedents", cell="S!B2") == ["S!A1", "S!A2", "S!A3"]
    assert op(op="dependents", cell="S!A2", transitive=False) == ["S!B1", "S!B2", "S!B3"]
    assert op(op="dependents", cell="S!A2") == ["S!B1", "S!C1", "S!B2", "S!B3"]
    assert op(op="typed", range="S!A1:B3") == ["S!A1", "S!A2", "S!A3"]
    with pytest.raises(ValueError, match="holds a formula"):
        op(op="whatif", set={"S!B2": 5}, read="S!C1")
    assert tools.trace(p, "S!A2", True, True, compact=True).splitlines()[1] == \
        "4 cells that depend on it: S!B1:B3, S!C1"
    for cell in ("S!B1", "S!B3"):
        assert tools.trace(p, cell, compact=True).splitlines()[1] == "3 direct precedents: S!A1:A3"
    tools._PAIRS.clear()


def test_a_whole_sheet_array_is_not_enumerated(tmp_path):
    wb = openpyxl.Workbook()
    wb.active["B1"] = 1
    wb.active["A1"] = ArrayFormula("A1:XFD1048576", "=1")
    p = _save(tmp_path, wb)
    assert model.load(p).array_cells == {"Sheet!A1": ["Sheet!B1"]}
    assert "not a formula" not in tools.trace(p, "Sheet!B1")


@pytest.mark.parametrize("budget", [250_000, 0])
@pytest.mark.parametrize("title, written", [("O'Brien", "'O''Brien'"), ("A#1", '"A#1"'), ("My Data", "'My Data'")])
def test_trace_on_sheets_whose_names_need_quotes(tmp_path, monkeypatch, title, written, budget):
    monkeypatch.setattr(tools, "MAX_INDEX_EDGES", budget)
    tools._PAIRS.clear()
    wb = openpyxl.Workbook()
    wb.active.title = title
    wb.active["A1"] = 1
    excel = "'" + title.replace("'", "''") + "'"
    wb.create_sheet("Calc")["B1"] = f"=SUM({excel}!A1:A2)"
    p = _save(tmp_path, wb)
    assert tools.trace(p, f"{written}!A1", True, compact=True).splitlines()[1] == "1 direct dependents: Calc!B1"
    assert "2 direct precedents" in tools.trace(p, "Calc!B1", compact=True)
    tools._PAIRS.clear()


def test_inputs_are_complete_past_100_000_cells(tmp_path):
    """The walk used to stop at about 100,000 cells and return a partial list without saying so."""
    last = 40_001
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["C1"] = 1
    for r in range(2, last + 1):
        ws[f"A{r}"], ws[f"B{r}"], ws[f"C{r}"] = 1, 1, f"=C{r - 1}+A{r}-B{r}"
    got, err = execute.run(model.load(_save(tmp_path, wb)), {"op": "inputs", "cell": f"Sheet!C{last}"})
    assert err is None
    assert len(got) == len(set(got)) == 2 * (last - 1) + 1
    assert got[0] == "Sheet!C1" and got[-1] == f"Sheet!B{last}"


def test_inputs_visit_overlapping_ranges_once(tmp_path, monkeypatch):
    last = 3_000
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = ws["B1"] = 1
    for r in range(2, last + 1):
        ws[f"A{r}"], ws[f"B{r}"] = 1, f"=B{r - 1}+SUM(A$1:A{r})"
    m = model.load(_save(tmp_path, wb))
    made = [0]
    addr = model.addr

    def counted(*args):
        made[0] += 1
        return addr(*args)
    monkeypatch.setattr(model, "addr", counted)
    assert len(m.typed_inputs(f"Sheet!B{last}")) == last + 1
    assert made[0] <= 2 * last                  # one visit per cell; the ranges add up to 4.5 million


def test_inputs_agree_with_the_plain_walk_on_random_workbooks(tmp_path):
    rng = random.Random(11)
    for n in range(12):
        wb = openpyxl.Workbook()
        sheets = [wb.active, wb.create_sheet("Two")]
        for ws in sheets:
            for r in range(1, 25):
                for c in "ABCDEF":
                    kind = rng.random()
                    if kind < 0.35:
                        ws[f"{c}{r}"] = rng.randint(0, 9)
                    elif kind < 0.4:
                        ws[f"{c}{r}"] = "text"
                    elif kind < 0.6:
                        x, y = sorted(rng.sample("ABCDEF", 2))
                        i, j = sorted((rng.randint(1, 26), rng.randint(1, 26)))
                        ws[f"{c}{r}"] = f"=SUM({rng.choice(('', 'Two!'))}{x}{i}:{y}{j})+{rng.choice('ABCDEF')}{rng.randint(1, 26)}"
            ws["H1"] = ArrayFormula("H1:H4", f"=A{rng.randint(1, 9)}:A{rng.randint(10, 24)}")
            ws["I1"] = "=H3+SUM(B:B)"
        m = model.load(_save(tmp_path, wb, f"{n}.xlsx"))
        for a in [*m.formulas, *m.array_owners, *m.array_members]:
            assert m.typed_inputs(a) == {p for p in m.transitive_precedents(a) if m.is_typed_number(p)}, a
