"""One prepared workbook must come from one revision (review 84af0cf, specialist 10: a replacement that kept the file's
mtime left the range read and the prepared index at the old value while the engine gave the new one)."""
import os

import openpyxl
import pytest

from cellprose.engine import run_operation
from cellprose.engine.store import prepare


def write(p, price, t):
    wb = openpyxl.Workbook()
    wb.active.append(["Price", price])
    wb.save(p)
    os.utime(p, (t, t))


def test_prepared_index_follows_content_even_when_mtime_is_preserved(tmp_path):
    p, cache = tmp_path / "s.xlsx", tmp_path / "cache"
    for price, t in [(11, 1_700_000_000), (22, 1_700_000_000), (33, 1_700_000_001)]:
        write(p, price, t)
        obj, _ = prepare(p, cache)
        assert run_operation(p, {"op": "value", "cell": "Sheet!B1"}, cache) == price
        for text in (obj.index_text, obj.full_text):
            assert str(price) in text and all(str(old) not in text for old in (11, 22, 33) if old != price)


def test_a_file_replaced_during_the_build_never_mixes_revisions(tmp_path, monkeypatch):
    """Audit F04: replacing the workbook while the index is read used to give a model of 11 and text of 22 under the
    digest of 11, and restoring the bytes later served that mixed entry."""
    from cellprose import tools
    from cellprose.engine import store
    p, other, cache = tmp_path / "s.xlsx", tmp_path / "other.xlsx", tmp_path / "cache"
    write(p, 11, 1_700_000_000)
    write(other, 22, 1_700_000_000)
    original = p.read_bytes()
    real_index = tools.index
    def swapping(path):
        other.replace(p)                      # the live file changes mid-build
        return real_index(path)
    monkeypatch.setattr(tools, "index", swapping)
    obj, _ = prepare(p, cache)
    monkeypatch.undo()
    assert obj.model.values["Sheet!B1"] == 11
    for text in (obj.index_text, obj.full_text):
        assert "11" in text and "22" not in text
    p.write_bytes(original)                   # restore the first revision: the cached entry must still be coherent
    again, meta = prepare(p, cache)
    assert meta["hit"] and again.model.values["Sheet!B1"] == 11 and "22" not in again.index_text + again.full_text
