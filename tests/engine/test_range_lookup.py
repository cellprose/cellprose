"""Dependents of cells read through ranges that the edge budget leaves unexpanded, and through array formulas."""
import json
import random
import zipfile
from types import SimpleNamespace

import openpyxl
import pytest
from openpyxl.worksheet.formula import ArrayFormula

import cellprose
from cellprose import tools
from cellprose.engine import ask, execute, lint, model, run_operation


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


def _count_reads(monkeypatch):
    """Count the entries that lookups read, matching or not."""
    read = [0]
    lookup = tools.RectIndex.at

    def counted(self, *args):
        for item in lookup(self, *args):
            read[0] += 1
            yield item
    monkeypatch.setattr(tools.RectIndex, "at", counted)
    return read


def test_every_rectangle_filed_under_a_block_covers_the_whole_block():
    """So a lookup never reads a rectangle that misses the cell, however crowded the neighbourhood is."""
    rng = random.Random(3)
    index, rects = tools.RectIndex(), {}
    for i in range(300):
        c1, r1 = rng.randint(1, 20), rng.randint(1, 200)
        rects[i] = (c1, r1, c1 + rng.randint(0, 20), r1 + rng.randint(0, 200))
        index.add("S", *rects[i], i)
    _, blocks = index._sheets["S"]
    for (rb, br, cb, bc), strips in blocks.items():
        for i in (i for strip in strips for items in strip for i in items):
            c1, r1, c2, r2 = rects[i]
            assert r1 <= (br << rb) + 1 and ((br + 1) << rb) <= r2 and c1 <= (bc << cb) + 1 and ((bc + 1) << cb) <= c2


FILLED_DOWN = {
    "row ranges": (86_001, "=E{p}+SUM(A{r}:D{r})"),
    "growing ranges beside the column": (12_001, "=E{p}+SUM(F$1:I{r})"),
    "growing ranges over the column itself": (12_001, "=SUM(E$1:E{p})"),
    "sliding windows": (30_001, "=E{p}+SUM(F{r}:H{w})"),
}


@pytest.mark.parametrize("backend", ["engine", "tools"])
@pytest.mark.parametrize("shape", FILLED_DOWN)
def test_tracing_a_long_column_past_the_budget(tmp_path, monkeypatch, backend, shape):
    last, formula = FILLED_DOWN[shape]
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in range(2, last + 1):
        ws[f"E{r}"] = formula.format(r=r, p=r - 1, w=r + 499)
    if backend == "engine":
        m = model.load(_save(tmp_path, wb))
        m.dependents_index
        ranges, read = len(m._big_refs), _count_reads(monkeypatch)
        reached = m.dependents("Sheet!E1", transitive=True)
        assert len(reached) == last - 1 and f"Sheet!E{last}" in reached
    else:
        wb._cellprose_dims = {"Sheet": (last, 9)}
        idx = tools._pair_index(wb)
        ranges, read = len(idx.big), _count_reads(monkeypatch)
        monkeypatch.setattr(tools, "_load", lambda path: (wb, wb))
        report = tools.trace("b.xlsx", "Sheet!E1", dependents=True, transitive=True, compact=True)
        assert report.splitlines()[1] == f"{last - 1} cells that depend on it: Sheet!E2:E{last}"
    assert ranges > 10_000
    assert read[0] <= 32 * ranges                 # grows with the ranges, not with cells x ranges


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
    assert "not a formula" not in tools.trace(p, "Sheet!XFD1048576")       # a blank cell of the array
    assert "(array result)  # ?" in tools.trace(p, "Sheet!XFD1048576")


def _sparse_array_book(tmp_path, cached=()):
    """B1:B50001 = A1*2 as one array, over the listing limit. Only `cached` cells of it are stored."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = 7
    ws["B1"] = ArrayFormula("B1:B50001", "=A1*2")
    for cell, v in cached:
        ws[cell] = v
    ws["D1"] = "=B50001+1"
    ws["D2"] = "=SUM(B49990:B50000)"
    ws["D3"] = "=SUM(C1:C9)"
    return _save(tmp_path, wb)


def test_missing_results_of_a_large_array_are_reported_not_read_as_blanks(tmp_path):
    p, cache = _sparse_array_book(tmp_path, [("B49999", 5), ("B50000", 5)]), tmp_path / "cache"
    ops = {"q1": {"op": "calc", "expr": "99+SUM(S!B49998:B50001)"}, "q2": {"op": "calc", "expr": "99+SUM(S!B49999:B50000)"},
           "q3": {"op": "value", "cell": "S!B50001"}}
    for op in (ops["q1"], ops["q3"]):
        with pytest.raises(ValueError, match="no cached value"):
            run_operation(p, op, cache)
    res = ask(p, [{"id": k, "q": k} for k in ops], lambda system, prompt: SimpleNamespace(text=json.dumps(ops)),
              cache_root=cache, strict=True)
    assert res.answers == {"q2": 109} and res.sources == {"q2": "computed"}


@pytest.mark.parametrize("cached", [(), [("B2", 14)]])
def test_tracing_through_missing_cells_of_a_large_array(tmp_path, cached):
    p, cache = _sparse_array_book(tmp_path, cached), tmp_path / "cache"
    m = model.load(p)
    assert len(m.array_members) <= 2                               # the array is not listed cell by cell
    for cell in ("S!D1", "S!D2", "S!B50001", "S!B40000"):
        assert run_operation(p, {"op": "inputs", "cell": cell}, cache) == ["S!A1"]
        assert "S!A1" in m.transitive_precedents(cell)
    assert m.typed_inputs("S!D3") == set()
    listed = {"S!B1", "S!B50001", "S!D1", "S!D2"} | {f"S!{c}" for c, _ in cached}
    assert m.dependents("S!A1", transitive=True) == listed
    assert m.dependents("S!B50001") == {"S!D1"}
    assert f"{len(listed)} cells that depend on it" in tools.trace(p, "S!A1", True, True, compact=True)
    assert "S!A1" in tools.trace(p, "S!B40000", compact=True).splitlines()[1]


def test_a_blank_row_at_the_end_of_an_array_is_inside_the_sheet(tmp_path):
    """B:B must reach the array's last cells even when the file does not store them."""
    p = _sparse_array_book(tmp_path)
    m = model.load(p)
    assert m.dims["S"] == (50_001, 4)
    with pytest.raises(ValueError, match="no cached value"):
        run_operation(p, {"op": "calc", "expr": "SUM(S!B2:B9)"}, tmp_path / "cache")


STORED_EMPTY = ['<c r="B2" t="str"><v></v></c>', '<c r="B2" t="str"><v/></c>',
                '<c r="B2" t="inlineStr"><is><t></t></is></c>']
NOT_STORED = ['<c r="B2" t="str"/>', '<c r="B2" t="str"></c>', '<c r="B2"><v/></c>', '<c r="B2" t="e"/>', None]


def _array_book_with(tmp_path, ref, cell):
    """`{=A1:A3&""}` over `ref` with B1 not calculated, B3 = 10 and B2 written as the given XML (None: left out)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["B1"], ws["B3"], ws["C1"] = ArrayFormula(ref, '=A1:A3&""'), 10, "=B2"
    src, p = _save(tmp_path, wb, "raw.xlsx"), tmp_path / "book.xlsx"
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(p, "w") as b:
        for n in a.namelist():
            data = a.read(n)
            if n == "xl/worksheets/sheet1.xml" and cell:
                assert b'<row r="3">' in data
                data = data.replace(b'<row r="3">', f'<row r="2">{cell}</row><row r="3">'.encode())
            b.writestr(n, data)
    return p


def _ask_total(p, cache):
    op = json.dumps({"q1": {"op": "calc", "expr": "99+SUM(S!B2:B3)"}})
    return ask(p, ["What is the total?"], lambda system, prompt: SimpleNamespace(text=op), cache_root=cache, strict=True)


@pytest.mark.parametrize("ref", ["B1:B3", "B1:B60000"])
@pytest.mark.parametrize("cell", STORED_EMPTY)
def test_stored_empty_text_in_an_array_is_a_known_result(tmp_path, ref, cell):
    p, cache = _array_book_with(tmp_path, ref, cell), tmp_path / "cache"
    assert _ask_total(p, cache).answers["q1"] == 109
    assert run_operation(p, {"op": "value", "cell": "S!B2"}, cache) == ""
    assert tools.trace(p, "S!B2", compact=True).startswith('S!B2: (array result)  # ""')
    assert not lint.empty_refs(model.load(p))
    with pytest.raises(ValueError, match="no cached value"):
        run_operation(p, {"op": "calc", "expr": "SUM(S!B1:B3)"}, cache)


@pytest.mark.parametrize("ref", ["B1:B3", "B1:B60000"])
@pytest.mark.parametrize("cell", NOT_STORED)
def test_an_array_cell_without_a_stored_result_is_missing(tmp_path, ref, cell):
    p, cache = _array_book_with(tmp_path, ref, cell), tmp_path / "cache"
    assert "q1" not in _ask_total(p, cache).answers
    with pytest.raises(ValueError, match="no cached value"):
        run_operation(p, {"op": "value", "cell": "S!B2"}, cache)
    assert tools.trace(p, "S!B2", compact=True).startswith("S!B2: (array result)  # ?")


def test_index_and_find_show_array_results_as_results(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    for r in range(1, 61):
        ws.cell(row=r, column=1, value=f"row {r}")
    ws["B1"] = ArrayFormula("B1:C1", "=A1:A2")
    ws["C2"], ws["D1"] = "x", "end"
    p = _save(tmp_path, wb)
    assert "first row: row 1|?|?|end" in "\n".join(tools.index_lines(*tools._load(p)))
    assert tools.find(p, "row 1", limit=1).startswith("S!A1: row 1 -> B1: ?")


@pytest.mark.parametrize("stored", [True, False])
def test_a_text_formula_needs_a_stored_result_to_be_empty(tmp_path, stored):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"], ws["B1"] = 1, '=IF(A1>5,1,"")'
    src, p = _save(tmp_path, wb, "raw.xlsx"), tmp_path / "book.xlsx"
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(p, "w") as b:
        for n in a.namelist():
            data = a.read(n)
            if n == "xl/worksheets/sheet1.xml":
                start = data.index(b'<c r="B1"')
                end = data.index(b"</c>", start)
                formula = b'<c r="B1" t="str"><f>IF(A1&gt;5,1,"")</f>' + (b"<v></v>" if stored else b"")
                data = data[:start] + formula + data[end:]
            b.writestr(n, data)
    op, cache = {"op": "calc", "expr": "99+SUM(S!A1:B1)"}, tmp_path / "cache"
    assert cellprose.needs_recalc(p) is not stored
    assert ("\n1|1|?\n" in cellprose.dumps(p, recalc="never")) is not stored
    assert tools.trace(p, "S!B1", compact=True).startswith('S!B1= IF(A1>5,1,"")  # ' + ('""' if stored else "?"))
    if stored:
        assert run_operation(p, op, cache) == 100
    else:
        with pytest.raises(ValueError, match="no cached value"):
            run_operation(p, op, cache)


def test_many_arrays_share_one_listing_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(model, "MAX_INDEX_EDGES", 100)
    monkeypatch.setattr(tools, "MAX_INDEX_EDGES", 100)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = 1
    for c in range(2, 12):
        a = ws.cell(row=1, column=c).coordinate
        ws[a] = ArrayFormula(f"{a}:{a[0]}40", f"={chr(ord(a[0]) - 1)}1:{chr(ord(a[0]) - 1)}40+1")
    m = model.load(_save(tmp_path, wb))
    assert len(m.array_members) == 2 * 39
    assert m.typed_inputs("Sheet!K40") == {"Sheet!A1"}
    assert "Sheet!K1" in m.dependents("Sheet!A1", transitive=True)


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


def test_rectangles_agree_with_the_plain_walk_on_random_workbooks(tmp_path, monkeypatch):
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
        p = _save(tmp_path, wb, f"{n}.xlsx")
        m = model.load(p)
        with monkeypatch.context() as tight:              # the same workbook with every range and array kept as a rectangle
            for mod in (model, tools):
                tight.setattr(mod, "MAX_EXPAND", 1)
                tight.setattr(mod, "MAX_INDEX_EDGES", 0)
            t = model.load(p)
            t.dependents_index
            assert m.array_members and t.large_arrays and not m.large_arrays
            for a in [*m.formulas, *m.array_owners, *m.array_members]:
                want = {x for x in m.transitive_precedents(a) if m.is_typed_number(x)}
                assert m.typed_inputs(a) == want and t.typed_inputs(a) == want, a
            tools._PAIRS.clear()
            holds_formula = {*m.formulas, *m.array_owners}
            for a in ("Sheet!A3", "Sheet!H1", "Two!H3", "Two!D7", *list(m.formulas)[:10]):
                for deep in (False, True):
                    want = m.dependents(a, deep) & holds_formula
                    assert t.dependents(a, deep) & holds_formula == want, (a, deep)
                    shown = tools.trace(p, a, True, deep, limit=10_000).splitlines()[2:]
                    assert {x.split("= ")[0].split(": ")[0] for x in shown} & holds_formula == want, (a, deep)
            tools._PAIRS.clear()
