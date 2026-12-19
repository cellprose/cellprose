"""Files frozen for the posted benchmark run and its addendum keep their recorded bytes.

benchmarks/freeze/benchmark.json and addendum.json record the SHA-256 of every file the posted digests cover. Editing
one of them (even a comment) means freeze.py no longer reproduces the posted digest. src/ and docs/ files are checked against the v0.4.0 tag (below). Dataset files rebuilt by scripts
are not committed, so they are skipped here.
"""
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SPEC_OF_RECORD = ("src/", "docs/")      # code and spec move on after the run; the tag keeps what the run used


@pytest.mark.parametrize("manifest", ["benchmark.json", "addendum.json"])
def test_frozen_files_keep_their_bytes(manifest):
    files = json.loads((ROOT / "benchmarks" / "freeze" / manifest).read_text())["files"]
    changed = [p for p, h in files.items()
               if not p.startswith(SPEC_OF_RECORD) and (ROOT / p).exists() and hashlib.sha256((ROOT / p).read_bytes()).hexdigest() != h]
    assert not changed, f"frozen files changed: {changed}"


FREEZE_TAG = "v0.4.0"


@pytest.mark.parametrize("manifest", ["benchmark.json", "addendum.json"])
def test_frozen_source_files_match_the_release_tag(manifest):
    """The package under src/ and the specs under docs/ move on (0.4.1 and later). What the benchmark ran is the v0.4.0 tag,
    so the manifest's src/ and docs/ hashes are checked against the blobs of that tag, not against the working tree."""
    if subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{FREEZE_TAG}"], cwd=ROOT,
                      capture_output=True).returncode != 0:
        pytest.skip(f"tag {FREEZE_TAG} is not in this checkout (fetch tags to run this check)")
    files = json.loads((ROOT / "benchmarks" / "freeze" / manifest).read_text())["files"]
    bad = []
    for p, h in files.items():
        if p.startswith(SPEC_OF_RECORD):
            blob = subprocess.run(["git", "show", f"{FREEZE_TAG}:{p}"], cwd=ROOT, capture_output=True, check=True).stdout
            if hashlib.sha256(blob).hexdigest() != h:
                bad.append(p)
    assert not bad, f"frozen source files differ from {FREEZE_TAG}: {bad}"
