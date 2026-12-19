"""write_cells must not change the source workbook unless overwrite=true is passed (audit F01).

Every explicit output_path that names the source by another route (same path, `..` segments, symlink, hard link)
is refused and leaves the original bytes alone."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import openpyxl
import pytest

pytest.importorskip("mcp")
from cellprose import mcp_server  # noqa: E402


def _digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def src(tmp_path, monkeypatch):
    monkeypatch.delenv("CELLPROSE_ROOT", raising=False)
    monkeypatch.delenv("SHEETMARK_ROOT", raising=False)
    p = tmp_path / "book.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = 5
    wb.save(p)
    return p


def _write(src, **kw):
    return mcp_server.write_cells(str(src), [{"cell": "Sheet!A1", "value": 9}], **kw)


def _alias(kind, src: Path) -> str:
    d = src.parent
    if kind == "exact":
        return str(src)
    if kind == "parent":
        (d / "sub").mkdir(exist_ok=True)
        return str(d / "sub" / ".." / src.name)
    if kind == "symlink":
        (d / "link.xlsx").symlink_to(src)
        return str(d / "link.xlsx")
    if kind == "hardlink":
        os.link(src, d / "hard.xlsx")
        return str(d / "hard.xlsx")
    raise AssertionError(kind)


@pytest.mark.parametrize("kind", ["exact", "parent", "symlink", "hardlink"])
def test_alias_of_source_is_refused_and_source_unchanged(src, kind):
    out = _alias(kind, src)
    before = _digest(src)
    with pytest.raises(Exception) as exc:
        _write(src, output_path=out)
    assert "overwrite" in str(exc.value)
    assert _digest(src) == before
    assert not list(src.parent.glob("*.edited.xlsx"))


def test_default_writes_a_copy_and_leaves_source(src):
    before = _digest(src)
    _write(src)
    assert _digest(src) == before
    assert (src.parent / "book.edited.xlsx").exists()


def test_new_output_path_leaves_source(src):
    before = _digest(src)
    _write(src, output_path=str(src.parent / "new.xlsx"))
    assert _digest(src) == before


def test_deliberate_overwrite_changes_source(src):
    before = _digest(src)
    _write(src, overwrite=True)
    assert _digest(src) != before
    assert openpyxl.load_workbook(src).active["A1"].value == 9
