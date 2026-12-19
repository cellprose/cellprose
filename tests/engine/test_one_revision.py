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


def test_a_file_replaced_between_hashing_and_reading_is_refused(tmp_path, monkeypatch):
    from cellprose.engine import store
    p = tmp_path / "s.xlsx"
    write(p, 1, 1_700_000_000)
    monkeypatch.setattr(store, "_sha", lambda path: "0" * 64)      # the key was taken from bytes that are no longer there
    with pytest.raises(RuntimeError, match="changed while"):
        prepare(p, tmp_path / "cache")
    assert not list((tmp_path / "cache").glob("*.pkl"))             # nothing cached under a mixed revision
