"""A content-addressed cache of everything built from a workbook once: the formula graph (WorkbookModel), the
Cellprose index and full text, and their token counts. The key is the file's SHA-256, so an edited file is a new
entry and a renamed copy is a hit.

    prepare(path, root) -> (Prepared, timings)     timings: {"hit": bool, "seconds": ..., "build_seconds": ...}

This is the "one-time conversion and indexing" cost of the architecture: the experiments report it separately from
the recurring cost of answering questions (cold start = build, warm = load from the cache).
"""
from __future__ import annotations

import hashlib
import pickle
import time
from dataclasses import dataclass
from pathlib import Path

from .context import full_text, tokens
from .model import WorkbookModel, load

def default_root() -> Path:
    """Where prepared workbooks are cached: $CELLPROSE_CACHE, else the user cache directory."""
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


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    h.update(Path(path).read_bytes())
    return h.hexdigest()


def build(path: Path) -> Prepared:
    from .. import tools
    from ..tools import index
    t0 = time.perf_counter()
    tools._pair.cache_clear()       # that cache is keyed by (path, mtime); a replacement that keeps mtime would be read stale
    m = load(path)
    m.dependents_index      # noqa: B018 - built now so a cached copy carries it
    idx = index(path)
    full = full_text(path)
    return Prepared(m.sha256, m, idx, full, tokens(idx), tokens(full), time.perf_counter() - t0)


def prepare(path, root: Path | None = None) -> tuple[Prepared, dict]:
    path = Path(path)
    root = Path(root) if root else default_root()
    t0 = time.perf_counter()
    key = _sha(path)
    f = Path(root) / f"{key}.pkl"
    if f.exists():
        with f.open("rb") as fh:
            p = pickle.load(fh)
        p.model.path = path
        return p, {"hit": True, "seconds": time.perf_counter() - t0, "build_seconds": p.build_seconds}
    p = build(path)
    if p.sha256 != key:
        raise RuntimeError(f"{path} changed while it was being read (content hash differs before and after); read it again")
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("wb") as fh:
        pickle.dump(p, fh, protocol=pickle.HIGHEST_PROTOCOL)
    return p, {"hit": False, "seconds": time.perf_counter() - t0, "build_seconds": p.build_seconds,
               "bytes": f.stat().st_size}
