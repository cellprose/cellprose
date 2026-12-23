# Freeze manifest

`benchmark.json` lists the SHA-256 of every file the benchmark run depends on (docs/PROTOCOL.md section 9), plus one
digest over them: the SHA-256 of the lines `<path> <sha256>\n` sorted by path. The digest is posted publicly with a
date before the run. It depends only on paths and contents, so it can be checked from any copy of the repository plus
the two datasets. This README is not part of the manifest.

Check: `python3 benchmarks/freeze.py` rewrites `benchmark.json`; the printed digest must match the posted one. Any edit
to a listed file changes the digest, so after the posting such an edit is a deviation and goes in the write-up.

`pilot2.json` belongs to development data (`external/realworld3/`) and is not part of the benchmark.

## After the run

`tests/test_freeze_files.py` is the gate. Files outside `src/` and `docs/` must exist and match here (a missing one fails).
`src/` and `docs/` entries are checked against the `v0.4.0` tag instead of the working tree, because the package moves on
from 0.4.1. Without the tag the check skips on a developer machine; with `CELLPROSE_REQUIRE_FREEZE=1` (set in CI and in the
release workflow, which fetch the full history) a missing tag fails. Downloaded datasets (`external/realworld2/`,
`external/spreadsheetbench/`) are listed separately and are not checked in place. To reproduce the run, check out `v0.4.0`.
