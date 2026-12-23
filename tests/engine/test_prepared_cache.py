"""Prepared caches are versioned: entries written by older code are rebuilt, not loaded (audit F13)."""
import pickle

import openpyxl
import pytest

from cellprose.engine import store
from cellprose.engine.store import prepare


def _book(p):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = 5, "=A1*2"
    wb.save(p)


def test_entry_from_old_code_is_ignored_and_rebuilt(tmp_path):
    p, cache = tmp_path / "s.xlsx", tmp_path / "cache"
    _book(p)
    obj, _ = prepare(p, cache)
    # what the previous release wrote: unversioned name, a model without the newer fields
    legacy = cache / f"{obj.sha256}.pkl"
    old = pickle.loads(pickle.dumps(obj))
    for field in ("_big_refs", "known_empty", "errors", "array_owners"):
        old.model.__dict__.pop(field, None)
    legacy.write_bytes(pickle.dumps(old))
    for f in cache.glob("v*.pkl"):
        f.unlink()
    fresh, meta = prepare(p, cache)
    assert not meta["hit"]                                    # rebuilt, not loaded from the legacy file
    assert fresh.model.dependents("Sheet!A1") == {"Sheet!B1"}  # public dependents work on the rebuilt model
    assert legacy.exists()                                    # legacy file left alone, just never read


def test_entry_with_wrong_schema_or_digest_is_a_miss(tmp_path):
    p, cache = tmp_path / "s.xlsx", tmp_path / "cache"
    _book(p)
    obj, _ = prepare(p, cache)
    f = next(cache.glob("v*.pkl"))
    obj.cache_version = store.CACHE_VERSION - 1
    f.write_bytes(pickle.dumps(obj))
    assert not prepare(p, cache)[1]["hit"]
    f.write_bytes(b"truncated")
    assert not prepare(p, cache)[1]["hit"]
    assert prepare(p, cache)[1]["hit"]


@pytest.mark.parametrize("version", [4, 5, 6, 7, 8])
def test_older_reverse_index_is_rebuilt(tmp_path, monkeypatch, version):
    p, cache = tmp_path / "s.xlsx", tmp_path / "cache"
    _book(p)
    with monkeypatch.context() as older:
        older.setattr(store, "CACHE_VERSION", version)
        old, _ = prepare(p, cache)
    old.model._dependents = {}
    old.model._big_refs = [(old.model.refs["Sheet!B1"][0], "Sheet!B1")]
    (cache / f"v{version}-{old.sha256}.pkl").write_bytes(pickle.dumps(old))

    fresh, meta = prepare(p, cache)
    assert not meta["hit"]
    assert fresh.model.dependents_index == {"Sheet!A1": {"Sheet!B1"}}
    assert fresh.model._big_refs == []
    assert prepare(p, cache)[1]["hit"]
