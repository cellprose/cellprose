# Protocol for the 0.4 held-out run (pre-registration)

Status: **written before the held-out set was built and before any model call on it.** Amendments before the freeze
are listed at the end; after the freeze there are none.

## 1. Question

Does plan-and-execute, as shipped in Cellprose 0.4 (`cellprose.engine.plan`, the code behind `cellprose ask`), cost less
per correct answer than the strongest XLSX agent we can build, at equal accuracy, on workbooks and questions that
neither the engine nor the agent were developed against?

## 2. What is frozen

| Item | Value |
|---|---|
| Code under test | `src/cellprose/engine/` and `benchmarks/bench2/` at commit `0342da4` of `cellprose/cellprose` branch `claude/project-thread-6vzj7g` |
| Arms | `cp_ask` (shipped `ask`: slice, one plan call, engine, one repair), `xlsx_pro` (bash with python3, openpyxl, pandas, formulas, LibreOffice; read_file, view_xlsx, recalc; 40 turns, $1 per call), `cp_full` (the whole workbook as Cellprose in the prompt), `cp_lean` (index in the prompt, read_ranges, find, trace, whatif; the lean agent of Addendum A) |
| Models | Claude Haiku 5.5, GPT-6 Luna, Claude Sonnet 5.5, GPT-6.1 Sol, at the model ids in `benchmarks/runner/models.py` at commit `0342da4` |
| Repeats | 2 on every model |
| Mode | batch: one call per (arm, model, workbook, repeat) answers all the workbook's questions, as in the published benchmark |
| Pricing | every token at list price, uncached, from `benchmarks/runner/models.py`; billed cost reported beside it |
| Scoring | `benchmarks/bench2/score2.py`: exact match (list equals the truth set; value within 0.5% relative for non-integers, 0.01 for integers; strings case-insensitive). F1 for lists is reported beside it |
| Statistics | the published paired bootstrap over workbooks (`benchmarks/stats.py`), 95% intervals |
| Spend | approved cap in the project thread; the run stops starting calls at the cap and reports what finished |

## 3. The held-out set

16 workbooks: 12 generated (`opmodel`, `ledger`, `budget`, in three sizes, from `benchmarks/bench2/families.py`) and 4
real Damodaran models (`dam_cfroi`, `dam_distress`, `dam_fcff3st`, `dam_lboval`) that no earlier question set, run or arm
has used. About 128 questions in five categories (simple, formula, financial, multistep, large), written by the rules in
`benchmarks/bench2/questions.py` with the held-out wording pool. The seed is new, random and private; it is never
committed. The committed manifest (`benchmarks/bench2/heldout04_manifest.json`, 16 workbooks, 127 questions) holds a SHA-256 of every workbook and of its questions file; the workbooks, questions and seed stay private until the run is scored.

This is **not** the held-out set of the research study (E43, E44): that set's workbooks and questions have been seen by
the people tuning the engine, so it is dev data from here on.

## 4. Order of events

1. Code frozen at commit `0342da4` (committed, pushed).
2. This protocol committed and pushed.
3. Seed drawn, set built, manifest committed and pushed; digest of protocol + manifest posted publicly.
4. Models called. No code, prompt, question or workbook changes after step 3. A crash is fixed only if it is an
   infrastructure failure; the affected calls are re-run and the fix is reported.
5. Scored once, by the committed scorer. Every arm, model and call is reported, including failures.

## 5. Pre-registered gates

These decide the *wording* of the release notes' claims, not whether 0.4 ships. They are the thresholds from the
roadmap (REPORT.md section 8, item 5).

- **G1 (accuracy):** `cp_ask` exact match is at least 98% on Haiku and on Luna.
- **G2 (parity):** on every model, `cp_ask` is no more than 1 point below `xlsx_pro` in exact match.
- **G3 (cost):** on at least 3 of 4 models, `cp_ask` cost per correct answer is at most 0.5 times `xlsx_pro`'s at list
  price.
- **G4 (no regression of the agent tools):** nothing else is claimed from the run beyond G1 to G3 and the tables.

Wording rules: a gate that passes is stated with its interval and limits; a gate that fails is stated as failed, with
the number. "More accurate" is never claimed unless the interval excludes zero. No pooling across models.

## 6. Limits stated in advance

- The set is written by the team that built the engine, from generators and real workbooks; no outside party wrote
  questions. Question types the engine was not designed for (explanation, judgment, charts, pivots, messy layouts) are
  not in it, so this measures the questions it was designed for.
- The generated families have the same layouts as the research set, so 23 of the 105 distinct question texts also appear
  in it (structure questions such as "which cells hold typed-in numbers in this range"); values, sizes of some tables
  and the other questions differ, and the real workbooks are all new. Counted as a limit, not hidden.
- One session and two repeats per model; spread is reported for every model.
- `xlsx_pro` is the strongest agent *we* could build, not a vendor's product.
- Cost per correct answer at list price for these workloads is a fraction of a cent on Haiku and Luna.
- Latency is reported and is not a gate; the research study found `ask` not faster than `xlsx_pro`.
- Nothing is compared with the earlier research runs or the 11 Nov 2026 run: different session, set and code.

## Amendments before the freeze

- 2026-12-15: repeats set to 2 on every model and the spend cap to $28 at list price, as the owner chose.
- 2026-12-15, disclosed: 170 calls (Haiku 5.5, 4 arms, about 16 workbooks, repeats 1 and 2; $0.71 at list price) were started on this set
  by mistake before this digest was published, under an earlier $16 approval. They were stopped, never scored or read for
  accuracy, and are set aside unused. The whole run starts again after the digest is public, so no scored call
  precedes it.
