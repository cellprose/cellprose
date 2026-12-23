"""Files frozen for the posted benchmark run and its addendum keep their recorded bytes.

benchmarks/freeze/benchmark.json and addendum.json record the SHA-256 of every file the posted digests cover.
Editing one of them (even a comment) means freeze.py no longer reproduces the posted digest.

Three classes of entry, each checked differently:

* tracked files outside src/ and docs/ (runner code, prompts, scorers, question files): must exist in the working tree
  with the recorded bytes. A missing one is a failure, not a skip.
* src/ and docs/ files (the package and spec move on after the run): checked against the blobs of the v0.4.0 tag.
  A missing tag skips locally. With CELLPROSE_REQUIRE_FREEZE=1 (CI and the release workflow set it) it fails, and a
  tag that lacks a listed blob fails everywhere.
* external datasets (EXTERNAL_PREFIXES: downloaded or licensed, never committed): listed here on purpose and not
  checked in place. `freeze.py` rebuilds them from the scripts, which are tracked and checked like any other file.
"""
import hashlib
import json
import os
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
MANIFESTS = ["benchmark.json", "addendum.json"]
SPEC_OF_RECORD = ("src/", "docs/")      # code and spec move on after the run; the tag keeps what the run used
EXTERNAL_PREFIXES = ("benchmarks/external/realworld2/", "benchmarks/external/spreadsheetbench/")
FREEZE_TAG = "v0.4.0"
REQUIRED = os.environ.get("CELLPROSE_REQUIRE_FREEZE") == "1"


def _files(manifest):
    return json.loads((ROOT / "benchmarks" / "freeze" / manifest).read_text())["files"]


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@lru_cache
def tracked_paths(root: Path) -> frozenset[str]:
    if tag_present(root):
        command = ["git", "ls-tree", "-r", "--name-only", "-z", FREEZE_TAG]
    else:
        command = ["git", "ls-files", "-z"]
    result = subprocess.run(command, cwd=root, capture_output=True, check=False)
    if result.returncode and tag_present(root):
        result.check_returncode()
    return frozenset(os.fsdecode(path) for path in result.stdout.split(b"\0") if path)


def classify(path: str, tracked: frozenset[str] = frozenset()) -> str:
    if path.startswith(EXTERNAL_PREFIXES) and path not in tracked:
        return "external"
    return "tag" if path.startswith(SPEC_OF_RECORD) else "tracked"


def check_tracked(files: dict, root: Path = ROOT) -> tuple[list[str], list[str]]:
    """(missing, changed) among the tracked entries."""
    missing, changed = [], []
    tracked = tracked_paths(root)
    for p, h in files.items():
        if classify(p, tracked) != "tracked":
            continue
        f = root / p
        if not f.is_file():
            missing.append(p)
        elif _sha(f.read_bytes()) != h:
            changed.append(p)
    return missing, changed


def tag_present(root: Path = ROOT) -> bool:
    return subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{FREEZE_TAG}"], cwd=root,
                          capture_output=True).returncode == 0


def check_tag(files: dict, root: Path = ROOT) -> tuple[list[str], list[str]]:
    """(absent from the tag, differing from the tag) among the src/ and docs/ entries."""
    absent, bad = [], []
    for p, h in files.items():
        if classify(p) != "tag":
            continue
        r = subprocess.run(["git", "show", f"{FREEZE_TAG}:{p}"], cwd=root, capture_output=True)
        if r.returncode != 0:
            absent.append(p)
        elif _sha(r.stdout) != h:
            bad.append(p)
    return absent, bad


@pytest.mark.parametrize("manifest", MANIFESTS)
def test_frozen_files_keep_their_bytes(manifest):
    missing, changed = check_tracked(_files(manifest))
    assert not missing, f"frozen files are missing from the checkout: {missing}"
    assert not changed, f"frozen files changed: {changed}"


@pytest.mark.parametrize("manifest", MANIFESTS)
def test_frozen_source_files_match_the_release_tag(manifest):
    """What the benchmark ran is the v0.4.0 tag, so the manifest's src/ and docs/ hashes are checked against its blobs."""
    if not tag_present():
        if REQUIRED:
            pytest.fail(f"tag {FREEZE_TAG} is not in this checkout and CELLPROSE_REQUIRE_FREEZE=1 (fetch with --tags / fetch-depth: 0)")
        pytest.skip(f"tag {FREEZE_TAG} is not in this checkout (fetch tags to run this check)")
    relative = f"benchmarks/freeze/{manifest}"
    historical = subprocess.check_output(["git", "show", f"{FREEZE_TAG}:{relative}"], cwd=ROOT)
    assert (ROOT / relative).read_bytes() == historical, f"{relative} differs from the published freeze manifest"
    absent, bad = check_tag(_files(manifest))
    assert not absent, f"{FREEZE_TAG} does not contain listed files: {absent}"
    assert not bad, f"frozen source files differ from {FREEZE_TAG}: {bad}"


@pytest.mark.parametrize("manifest", MANIFESTS)
def test_external_entries_are_only_the_declared_datasets(manifest):
    tracked = tracked_paths(ROOT)
    assert all(classify(p, tracked) != "external" for p in _files(manifest) if p in tracked)
    assert classify("benchmarks/external/realworld2/manifest.json", tracked) == "tracked"
    # the scripts that rebuild those datasets are tracked and therefore not exempt
    assert classify("benchmarks/external/realworld2.py") == "tracked"
    assert classify("benchmarks/external/spreadsheetbench.py") == "tracked"


def test_the_gate_fails_closed(tmp_path):
    """The checks themselves: a missing, changed or correct tracked file, and a missing tag blob, are told apart."""
    (tmp_path / "benchmarks").mkdir()
    (tmp_path / "benchmarks" / "ok.py").write_text("a")
    (tmp_path / "benchmarks" / "changed.py").write_text("b")
    files = {"benchmarks/ok.py": _sha(b"a"), "benchmarks/changed.py": _sha(b"zzz"), "benchmarks/gone.py": _sha(b"c"),
             "benchmarks/external/realworld2/w.xlsx#cells": "0" * 64}
    missing, changed = check_tracked(files, tmp_path)
    assert missing == ["benchmarks/gone.py"] and changed == ["benchmarks/changed.py"]
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    assert not tag_present(tmp_path)
    if tag_present():       # pragma: no cover - the real tag in this checkout
        absent, _ = check_tag({"src/missing.py": "0" * 64}, tmp_path)
        assert absent
