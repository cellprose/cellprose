# Ask a workbook (0.4)

Cellprose 0.4 adds `cellprose ask` and the `ask_workbook` MCP tool. The file format is unchanged. What changes is who does
the calculating: the model decides what to compute, and an engine computes it exactly on the whole workbook.

1. The workbook is parsed once into a model (values, formulas, the formula graph, row and column labels) and cached by file hash.
2. The model sees a small slice of the workbook as Cellprose, about 6,000 tokens, and writes one JSON plan.
3. The engine runs the plan: `value`, `calc`, `query`, `inputs`, `dependents`, `whatif`, `audit` and a few more.
4. If a step fails, there is one repair call. After that a question has no answer rather than a guess.

```bash
cellprose ask model.xlsx "What is total revenue in 2027?" --model anthropic:claude-haiku-5-5
cellprose audit model.xlsx        # typed-in overrides, broken patterns, hard-coded numbers; no model
```

The full description is in [the engine reference](/reference/engine).

## What we measured

A pre-registered run on a new private set, separate from the 11 November run. The protocol was written and its digest
posted before any scored call (see the first limit below): [protocol](/reference/protocol-04) and the [public gist](https://gist.github.com/Utkarsh-Gaikwad/d2f5b0f09bf2ae18a647f7510ec8921c).
16 workbooks (12 generated, 4 real), 127 questions, four models, two repeats, 512 calls, every token priced uncached.
`ask` against `xlsx_pro`, the strongest XLSX agent we could build (a shell with Python, openpyxl, pandas and
LibreOffice, 40 turns):

| Model | Exact match, `ask` / `xlsx_pro` | Cost per correct answer, `ask` as a share of `xlsx_pro` (list price) | Billed |
|---|---|---|---|
| Claude Haiku 5.5 | 99.6% / 96.5% | 0.30 | 0.44 |
| GPT-6 Luna | 97.6% / 96.5% | 0.29 | 0.27 |
| Claude Sonnet 5.5 | 99.2% / 96.1% | 0.23 | 0.46 |
| GPT-6.1 Sol | 99.6% / 100.0% | 0.42 | 0.44 |

`ask` was cheaper per correct answer on all four models and no more than 0.4 points less accurate on any. It did **not**
meet every pre-registered gate: the bar of 98% exact match on the two cheaper models was missed by GPT-6 Luna at 97.6%.
The accuracy differences are a few questions, so the claim is "cheaper at equal accuracy", not "more accurate".

## Limits

- 170 calls (Claude Haiku 5.5, all four arms, $0.71 at list price) were started on this set by mistake before the digest was posted. They were stopped, never scored or read for accuracy, and set aside; the whole run was started again after the digest was public. A note saying so was drafted into the protocol and taken out before the digest was posted, so it is disclosed here instead.
- Some ground truth comes from the same code `ask` runs: structure questions (which inputs feed a cell, which formulas break their row's pattern) from Cellprose's own workbook model, and what-if answers from the same LibreOffice recalculation the engine uses. `xlsx_pro` had to reach the same answers its own way.
- We wrote the set. No outside party wrote questions, and explanation, judgment, charts and pivots are not in it.
- 23 of the 105 distinct question texts also appear in an earlier research set that used the same generated layouts.
- One session and two repeats per model.
- `xlsx_pro` is our own agent, not a vendor's product.
- On the cheaper models the saving is a fraction of a cent per answer; it matters at volume or with expensive models.
- Not compared with the 11 November run, which used a different session, corpora and code.
- The set is private; its checksums are in the repository.

Details: [E45 in the repository](https://github.com/cellprose/cellprose/blob/main/experiments/E45-04-heldout.md).
