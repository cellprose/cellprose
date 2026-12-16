# Contributing to Cellprose

Thanks for helping. Cellprose is a file format, a reference implementation and a benchmark, so a change can touch the
spec, the code or the published numbers. This page says what each needs.

## Ways to help

- **Bugs:** open an issue with the bug template. A small `.xlsx` (or the `.sheet.md` it produced) that shows the problem
  helps most.
- **Format changes:** open an issue with the format proposal template before writing code. The spec is versioned and
  other implementations follow it.
- **New writers or readers in other languages:** run the conformance kit (`conformance/`) and tell us how it went.
- **Docs and the website:** fixes are welcome as pull requests directly.

## Set up

```bash
pip install -e ".[dev,mcp]"
pytest -q                                  # Python package, CLI, MCP server
(cd js && npm test)                        # JavaScript writer
python conformance/check.py --encoder "node js/bin/cellprose-encode.js"
(cd site && npm ci && npm test)            # website
for d in integrations/*/; do (cd "$d" && pytest -q tests); done   # adapters (install them with pip install -e first)
```

LibreOffice is optional; a few tests that recalculate formulas are skipped without it.

## Pull requests

1. Branch from the latest `main` with a short descriptive name (`fix/fmt-rounding`, `docs/spec-typo`, `feat/viewer-tabs`).
2. Keep each pull request to one change, with tests for new behaviour.
3. Open the pull request against `main` and fill in the template. CI must pass before it is merged.

Some changes carry extra rules:

- **The format.** A change to what the writer emits updates `docs/SPEC.md` and adds or updates a golden test
  (`tests/golden/spec/`). Conformance cases 01–06 mirror those tests; change a case only together with the spec.
- **The package.** After changing `src/cellprose/`, refresh the skill's vendored copy (see `INTEGRATIONS.md`).
- **The benchmark.** Don't change the workbooks, questions or ground truth without saying so in the pull request:
  earlier results stop being comparable. Every new run gets its own file in `experiments/`, and any headline number
  is reported with its repeats, spread and limits.

## Licences

Code, website and benchmark tooling are under Apache-2.0; the spec and the conformance kit are under CC-BY-4.0. By
opening a pull request you agree that your contribution is licensed the same way as the files it changes.

## Conduct

Everyone taking part is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md). Security problems go through
[SECURITY.md](SECURITY.md), not public issues.
