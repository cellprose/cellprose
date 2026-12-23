"""Missing and empty results of array formulas: recalculation, the text, the read back, and the JS writer."""
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import openpyxl
import pytest
from openpyxl.worksheet.formula import ArrayFormula

import cellprose
from cellprose.recalc import soffice

ENCODE = Path(__file__).resolve().parent.parent / "js" / "bin" / "cellprose-encode.js"
NOTE = "? = formula with no cached value"
CELLS = {"omitted": None, "no v": '<c r="{a}" t="str">{f}</c>', "empty": '<c r="{a}" t="str">{f}<v/></c>',
         "number": '<c r="{a}">{f}<v>7</v></c>', "error": '<c r="{a}" t="e">{f}<v>#N/A</v></c>'}
SHOWN = {"omitted": "?", "no v": "?", "empty": "", "number": "7", "error": "#N/A"}


def _book(tmp_path, ref, anchor, member, loose=False):
    """An array formula at B1 over `ref`, with B1 and B2 stored as named in CELLS. Numbers in A1:A3 unless `loose`."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    for r in range(1, 4):
        ws.cell(row=r, column=6 if loose else 1, value=r)
    ws["B1"] = ArrayFormula(ref, '=A1:A3&""')
    raw, path = tmp_path / "raw.xlsx", tmp_path / "book.xlsx"
    wb.save(raw)
    with zipfile.ZipFile(raw) as zin, zipfile.ZipFile(path, "w") as zout:
        for name in zin.namelist():
            data = zin.read(name)
            if name == "xl/worksheets/sheet1.xml":
                text = data.decode()
                start = text.index('<c r="B1"')
                end = text.index("</c>", start) + 4
                formula = text[text.index("<f", start):text.index("</f>", start) + 4]
                text = text[:start] + CELLS[anchor].format(a="B1", f=formula) + text[end:]
                if CELLS[member]:
                    at = text.index('<c r="F2"') if loose else text.index("</c>", text.index('<c r="A2"')) + 4
                    text = text[:at] + CELLS[member].format(a="B2", f="") + text[at:]
                data = text.encode()
            zout.writestr(name, data)
    return path


def _js(path):
    node = shutil.which("node")
    return subprocess.run([node, str(ENCODE), str(path)], capture_output=True, check=True).stdout.decode() if node else None


@pytest.mark.parametrize("ref", ["B1:B2", "B1:B49999", "B1:B50001"])
@pytest.mark.parametrize("anchor", ["no v", "empty", "number", "error"])
@pytest.mark.parametrize("member", list(CELLS))
def test_array_results_in_a_grid(tmp_path, ref, anchor, member):
    path = _book(tmp_path, ref, anchor, member)
    gap = ref != "B1:B2" or "no v" in (anchor, member) or member == "omitted"
    text = cellprose.dumps(path, recalc="never")
    assert f"\n1|1|{SHOWN[anchor]}".rstrip("|") + "\n" in text
    assert f"\n2|2|{SHOWN[member]}".rstrip("|") + "\n" in text
    assert (NOTE in text) is gap
    assert cellprose.needs_recalc(path) is gap
    js = _js(path)
    assert js is None or js == text


@pytest.mark.parametrize("anchor, shown", [("no v", "?"), ("empty", '""'), ("number", "7")])
def test_a_loose_array_anchor(tmp_path, anchor, shown):
    path = _book(tmp_path, "B1:B2", anchor, "empty", loose=True)
    text = cellprose.dumps(path, recalc="never")
    assert f"\nB1: {shown}\n" in text
    assert (NOTE in text) is (anchor == "no v")
    js = _js(path)
    assert js is None or js == text
    assert cellprose.load(text).sheets[0].cells[(1, 2)].formula == 'A1:A3&""'


def test_a_gap_outside_every_region_is_noted(tmp_path):
    path = _book(tmp_path, "B1:B9", "number", "number")
    assert NOTE in cellprose.dumps(path, recalc="never")
    assert "?" not in cellprose.dumps(path, recalc="never", cell_range="A1:B2")
    assert NOTE in cellprose.dumps(path, recalc="never", cell_range="A1:B3")


def test_an_array_over_a_whole_sheet_is_not_listed(tmp_path):
    path = _book(tmp_path, "B1:XFD1048576", "number", "empty")
    assert cellprose.needs_recalc(path)
    assert "\n3|3|?\n" in cellprose.dumps(path, recalc="never")


def test_a_missing_array_result_does_not_read_back_as_text(tmp_path):
    text = cellprose.dumps(_book(tmp_path, "B1:B3", "no v", "omitted"), recalc="never")
    out = tmp_path / "back.xlsx"
    cellprose.load(text).to_xlsx(out)
    ws = openpyxl.load_workbook(out)["S"]
    assert ws["B2"].value is None and ws["B3"].value is None
    body = text.split("---\n", 2)[2]
    assert cellprose.dumps(out, recalc="never").split("---\n", 2)[2] == body
    typed = cellprose.load(text.replace("\n2|2|?\n", "\n2|2|'?\n"))
    assert typed.sheets[0].cells[(2, 2)].value == "?"


@pytest.mark.parametrize("written, value", [("?", None), ("'?", "?"), ("4", 4)])
def test_a_loose_array_member_reads_back(written, value):
    text = f"---\ncellprose: 0.3\n---\n\n# Sheet: S\n\n```cells\nB1: 1\nB5: {written}\nD5: ?\n```\n\n```arrays\nB1:B5 = A1:A5\n```\n"
    cells = cellprose.load(text).sheets[0].cells
    assert (cells[(5, 2)].value if (5, 2) in cells else None) == value
    assert cells[(5, 4)].value == "?"                       # not in an array


def test_reading_many_missing_array_results_is_not_quadratic():
    """One missing result in each of 10,000 arrays reads about as fast as the same table with every result."""
    n = 10_000
    arrays = "\n".join(f"B{r}:C{r} = A{r}*2" for r in range(1, n + 1))

    def read(result):
        rows = "\n".join(f"{r}|{r}|1|{result}" for r in range(1, n + 1))
        text = (f"---\ncellprose: 0.3\n---\n\n# Sheet: S\n\n## A1:C{n}\n\n#|A|B|C\n-|-|-|-\n{rows}\n\n"
                f"```arrays\n{arrays}\n```\n")
        start = time.perf_counter()
        cells = cellprose.load(text).sheets[0].cells
        return time.perf_counter() - start, len(cells)

    full, missing = min(read("1") for _ in range(3)), min(read("?") for _ in range(3))
    assert (full[1], missing[1]) == (3 * n, 2 * n)
    assert missing[0] < 8 * full[0]


@pytest.mark.skipif(not soffice(), reason="LibreOffice is not installed")
@pytest.mark.parametrize("anchor, member", [("no v", "number"), ("number", "omitted")])
def test_missing_array_results_are_recalculated(tmp_path, anchor, member):
    text = cellprose.dumps(_book(tmp_path, "B1:B3", anchor, member))
    assert "\n1|1|'1\n2|2|'2\n3|3|'3\n" in text and NOTE not in text
