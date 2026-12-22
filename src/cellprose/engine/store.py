"""A content-addressed cache of everything built from a workbook once: the formula graph (WorkbookModel), the
Cellprose index and full text, and their token counts. The key is the file's SHA-256, so an edited file is a new
entry and a renamed copy is a hit.

    prepare(path, root) -> (Prepared, timings)     timings: {"hit": bool, "seconds": ..., "build_seconds": ...}

This is the "one-time conversion and indexing" cost of the architecture: the experiments report it separately from
the recurring cost of answering questions (cold start = build, warm = load from the cache).
"""
from __future__ import annotations

import hashlib
import os
import pickle
import time
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .context import full_text, tokens
from .model import WorkbookModel, load

def default_root() -> Path:
    """Prepared workbook cache under the configured Cellprose cache directory."""
    import os
    env = os.environ.get("CELLPROSE_CACHE")
    base = Path(env) if env else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "cellprose"
    return base / "engine"


@dataclass
class Prepared:
    sha256: str
    model: WorkbookModel
    index_text: str
    full_text: str
    index_tokens: int
    full_tokens: int
    build_seconds: float
    cache_version: int = 0


CACHE_VERSION = 9
"""Bumped when the cached representation changes. Version 9 writes a missing array result as `?` and
takes a result for empty text only when the file stores one. The version is part of the cache file name, so old entries are skipped and rebuilt."""


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha(path: Path) -> str:
    return _sha_bytes(Path(path).read_bytes())


def build(path: Path, data: bytes | None = None) -> Prepared:
    """Build every view (model, index, full text) from ONE snapshot of the file's bytes. The snapshot is written to a
    private directory under the original file name and all readers are pointed at it, so a replacement of `path`
    while this runs cannot put two revisions into one entry."""
    import tempfile
    from ..tools import index
    t0 = time.perf_counter()
    path = Path(path)
    data = path.read_bytes() if data is None else data
    with tempfile.TemporaryDirectory(prefix="cellprose-snap-") as d:
        snap = Path(d) / path.name
        snap.write_bytes(data)
        m = load(snap)
        m.path = path
        m.dependents_index      # noqa: B018 - built now so a cached copy carries it
        idx = index(snap)
        full = full_text(snap)
    if m.sha256 != _sha_bytes(data):
        raise RuntimeError("internal error: snapshot hash differs from the bytes it was written from")
    return Prepared(m.sha256, m, idx, full, tokens(idx), tokens(full), time.perf_counter() - t0, CACHE_VERSION)


def _load_entry(f: Path, key: str) -> Prepared | None:
    """The cached Prepared for `key`, or None when the entry is absent, unreadable, from another cache version, or
    does not describe the revision its name says."""
    if not f.exists():
        return None
    try:
        with f.open("rb") as fh:
            p = pickle.load(fh)
    except Exception:       # noqa: BLE001 - a truncated or incompatible pickle is a miss, not a failure
        return None
    if not isinstance(p, Prepared) or getattr(p, "cache_version", None) != CACHE_VERSION or p.sha256 != key \
            or getattr(p.model, "sha256", None) != key:
        return None
    return p


def prepare(path, root: Path | None = None) -> tuple[Prepared, dict]:
    path = Path(path)
    root = Path(root) if root else default_root()
    t0 = time.perf_counter()
    data = path.read_bytes()                      # the one read: the key and every view come from these bytes
    key = _sha_bytes(data)
    f = Path(root) / f"v{CACHE_VERSION}-{key}.pkl"
    p = _load_entry(f, key)
    if p is not None:
        p.model.path = path
        return p, {"hit": True, "seconds": time.perf_counter() - t0, "build_seconds": p.build_seconds}
    p = build(path, data)
    f.parent.mkdir(parents=True, exist_ok=True)
    fh = tempfile.NamedTemporaryFile(dir=f.parent, prefix=f".{f.stem}-", suffix=".tmp", delete=False)
    tmp = Path(fh.name)
    try:
        with fh:
            pickle.dump(p, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, f)
    finally:
        tmp.unlink(missing_ok=True)
    return p, {"hit": False, "seconds": time.perf_counter() - t0, "build_seconds": p.build_seconds,
               "bytes": f.stat().st_size}


def snapshot(path, root: Path | None = None):
    """Context manager: (snapshot path, model) for ONE read of `path`. Every view a caller derives (slice text,
    operations, what-if recalculation) must use the snapshot path, never the live one, so they describe one revision.
    `model.sha256` is the digest of exactly the bytes in the snapshot."""
    import contextlib
    import tempfile

    @contextlib.contextmanager
    def _cm():
        src = Path(path)
        data = src.read_bytes()
        with tempfile.TemporaryDirectory(prefix="cellprose-rev-") as d:
            snap = Path(d) / src.name
            snap.write_bytes(data)
            prepared, _ = prepare(snap, root)
            if prepared.model.sha256 != _sha_bytes(data):
                raise RuntimeError("internal error: the prepared model does not describe the snapshot bytes")
            yield snap, prepared.model
    return _cm()
