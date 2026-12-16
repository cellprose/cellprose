# E45: Cellprose 0.4 pre-registered held-out run

**Date:** 15 Dec 2026. Protocol: [docs/PROTOCOL_04.md](../docs/PROTOCOL_04.md), frozen and posted as a public gist
(`d2f5b0f09bf2ae18a647f7510ec8921c`) before the first scored call. Code under test: `src/cellprose/engine/` and
`benchmarks/bench2/` at commit `0342da4`.

## Question
Does `cellprose ask` (plan-and-execute, as shipped in 0.4) cost less per correct answer than the strongest XLSX agent we
built (`xlsx_pro`), at equal accuracy, on a private set neither was developed against?

## Setup
16 workbooks (12 generated, 4 real Damodaran models used in no earlier run), 127 questions, private seed. Arms `cp_ask`,
`xlsx_pro`, `cp_full`, `cp_lean`; Haiku 5.5, GPT-6 Luna, Sonnet 5.5, GPT-6.1 Sol; 2 repeats each; one call per workbook
and repeat; 512 calls. Every token priced uncached at list price, billed cost beside it. Scorer `benchmarks/bench2/score2.py`
(exact match), paired bootstrap over workbooks. Full tables: `benchmarks/results/bench2_04/score.md`. Spend: $20.51 at list
price in the run, inside the $28 cap. Failures: 1 call (Sol, `cp_lean`, per-call cap), 0 infrastructure failures in the scored
set. A run interruption (environment restart) was resumed with the runner's own resume; finished calls were kept.

## Result: `cp_ask` against `xlsx_pro`, cost per correct answer (list price, 95% interval over workbooks)

| Model | Exact, `cp_ask` / `xlsx_pro` (pooled, 254 questions) | List ratio | Billed ratio | Median s per call, `cp_ask` / `xlsx_pro` |
|---|---|---|---|---|
| Haiku 5.5 | 99.6% / 96.5% | 0.30 [0.25, 0.36] | 0.44 [0.39, 0.50] | 8 / 11 |
| GPT-6 Luna | 97.6% / 96.5% | 0.29 [0.20, 0.39] | 0.27 [0.20, 0.37] | 10 / 17 |
| Sonnet 5.5 | 99.2% / 96.1% | 0.23 [0.20, 0.27] | 0.46 [0.42, 0.50] | 9 / 11 |
| GPT-6.1 Sol | 99.6% / 100.0% | 0.42 [0.36, 0.49] | 0.44 [0.38, 0.53] | 11 / 13 |

(The bootstrap tables in `score.md` average over workbooks, so their accuracy figures differ slightly from the pooled ones
here.) `cp_ask` made one model call on every workbook; no repair round was needed. The 0.3 arms (`cp_full`, `cp_lean`) cost
more per correct answer than `cp_ask` on every model (see `score.md`).

## Gates (PROTOCOL_04 section 5)
- **G1 (at least 98% exact on Haiku and Luna): failed.** Haiku 99.6%, Luna 97.6% (248 of 254; 3 misses in each repeat).
- **G2 (no more than 1 point below `xlsx_pro` on every model): passed.** Worst case Sol, 0.4 points below (99.6% against 100.0%).
- **G3 (ratio at most 0.5 at list price on at least 3 of 4 models): passed on all four.**

## What this supports
`cp_ask` was cheaper per correct answer than `xlsx_pro` on this set, on all four models, at list price and billed, and
no less accurate on any model beyond 0.4 points. It does not support "more accurate": the intervals on accuracy overlap
and the differences are a few questions. Luna's accuracy missed the pre-registered 98% bar.

## Deviation from the protocol
170 calls (Claude Haiku 5.5, all four arms, $0.71 at list price) were started on this set by mistake before the digest was posted. They were stopped, never scored or read for accuracy, and set aside; the whole run was started again after the digest was public. A note saying so was drafted into the protocol and taken out before the digest was posted, so it is disclosed here instead. The digest's hash is of the protocol without that note (commit `22cd251`); the note itself is in commit `5dcb9b9`.

## Limits (as pre-registered, plus what the run showed)
- Some ground truth comes from the same code `ask` runs: structure questions (which inputs feed a cell, which formulas break their row's pattern) from Cellprose's own workbook model, and what-if answers from the same LibreOffice recalculation the engine uses. `xlsx_pro` had to reach the same answers its own way.
- We wrote the set; no outside party wrote questions, and explanation, judgment, charts and pivots are not in it.
- 23 of 105 distinct question texts also appear in the earlier research held-out (same generated layouts); values and the real
  workbooks differ.
- One session, two repeats per model; exact match differs between the two repeats by up to 2.3 points for one arm and model (Luna `xlsx_pro`, 95.3% and 97.6%) and by up to 1.6 for `cp_ask` (Sonnet).
- `xlsx_pro` is the strongest agent we could build, not a vendor's product.
- The absolute saving is a fraction of a cent per answer on Haiku and Luna.
- Not compared with the 11 Nov run or the research runs: different session, set and code.
- The set stays private; checksums are in `benchmarks/bench2/heldout04_manifest.json`.
