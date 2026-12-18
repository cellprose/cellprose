# AGENTS.md (Cellprose)

Instructions for AI coding agents (Codex and others). `CLAUDE.md` and `CONTRIBUTING.md` hold the same rules in more detail; if they disagree with this file, ask the maintainer.

## What this repo is
Cellprose is an open plain-text format and engine for spreadsheet workbooks (`.sheet.md`, or `.cellprose.md`). Goals: (1) fewer tokens to a correct answer than CSV, Markdown or TOON; (2) every file is valid GitHub-Flavored Markdown. The format version is v0.3; the package is 0.4.x. `docs/SPEC.md` is the spec and wins over `docs/DESIGN.md`.

## Layout
- `src/cellprose/`: Python package (`writer.py` encoder, `mcp_server.py`, `cli.py`, engine under `engine/`).
- `tests/` (golden tests in `tests/golden/spec/`), `conformance/` (language-neutral kit), `js/` (Node writer), `site/` (VitePress website), `integrations/` (adapters), `skills/cellprose/` (agent skill, with a vendored copy of the package in `scripts/_vendor/`), `benchmarks/`, `experiments/`, `docs/`.

## Setup and checks (run before every PR)
```bash
pip install -e ".[dev,mcp]"
pytest -q
(cd js && npm test)
python conformance/check.py --encoder "node js/bin/cellprose-encode.js"
(cd site && npm ci && npm test)      # only if you touched site/
```
LibreOffice is optional; a few recalculation tests skip without it. Do not run benchmarks (they spend real money).

## Rules
1. **Pull requests only.** Never commit or push to `main`. Branch from the latest `main` (`feat/…`, `fix/…`, `docs/…`, `exp/…`, `chore/…`), keep one change per PR, add tests, open the PR into `main` and fill in the template. Never merge your own PR; a maintainer reviews and merges. CI must pass.
2. **Format changes** update `docs/SPEC.md` and add or update a golden test. Conformance cases 01 to 06 mirror `tests/golden/spec/`; change them only together with the spec. The serialization must stay canonical (same workbook, same bytes).
3. **After changing `src/cellprose/`**, refresh `skills/cellprose/scripts/_vendor/` (see `INTEGRATIONS.md`).
4. **Benchmark integrity.** Do not change workbooks, questions or ground truth without saying so in the PR. Every new run gets its own file in `experiments/`. Any headline number must say what it was measured on (workbooks, questions, models, repeats), what it is compared against, and its spread and limits. Never compare runs from different sessions. Price tokens as uncached. Do not claim SOC 2, enterprise-grade, hallucination-free, or that hosted features beat agents unless a pre-registered result says so.
5. **Spending.** Estimate cost first and ask before any run costing more than $5.
6. **Security.** No secrets, keys, tokens or customer files in the repo, tests or logs. Treat workbooks and model-written formulas as untrusted input (bound loops, powers, memory; see recent engine fixes). Report vulnerabilities per `SECURITY.md`, not in public issues.
7. **Public repo.** Keep prices, plans, outreach and strategy out of this repository.
8. **Authorship.** Commits go under the maintainer's identity as instructed in the task; do not invent an identity or use a noreply address. (How a second contributor's commits are credited is still being settled; ask.)
9. Commit in small steps with clear messages. Keep `docs/` in step with code.
