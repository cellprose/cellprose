# The Cellprose engine (v0.4)

Cellprose 0.4 adds a parsed, queryable model of a workbook next to the text format, and one way to use it: **plan and
execute**. The text format (SPEC.md) is unchanged: a v0.3 file is a v0.4 file.

## Why

Putting a workbook in a prompt, or letting an agent page through it with tools, makes the model do arithmetic and counting
in its head. Large tables are where that fails (counting 3,000 rows, summing a filtered column, walking a chain of
formulas). The engine does those parts exactly, and the model only decides what to compute.

## How `ask` works

1. **Ingest, once per file version.** Hash the file; on a miss, parse it into a `WorkbookModel` (values, formulas, the
   precedent and dependent graph, row and column labels) and cache it under `$CELLPROSE_CACHE` (default
   `~/.cache/cellprose/engine`). An edited file is a new entry.
2. **Ground and slice.** Find the cells each question names (explicit references, labels, quoted text) and render them,
   their precedents and a few dependents as Cellprose, within a 6,000-token budget. A workbook that fits is sent whole.
3. **Plan.** One model call returns, per question, an answer or one operation (below) as JSON.
4. **Execute.** The engine runs each operation on the whole workbook.
5. **Repair once.** A failed operation, a wrong answer type or a `need` request gets one more call with the engine's
   message. Nothing is retried after that, and a question that still fails has no answer rather than a guessed one.

```bash
cellprose ask model.xlsx "What is total revenue in 2027?" "Which region has the highest sales?" \
    --model anthropic:claude-haiku-5-5            # or openai:<model>; needs that SDK and API key
cellprose audit model.xlsx                        # overrides, broken patterns, literals, errors; no model call
```

```python
from cellprose.engine import ask, run_operation
from cellprose.engine.providers import get_provider
res = ask("model.xlsx", ["What is total revenue in 2027?"], get_provider("anthropic:claude-haiku-5-5"))
res.answers, res.rounds, res.input_tokens, res.trace    # trace lists every operation that ran
run_operation("model.xlsx", {"op": "query", "table": "Orders", "agg": "sum", "column": "Amount",
                              "where": [["Region", "=", "North"]]})         # no model call
```

Any `complete(system, prompt)` callable that returns an object with `.text` works in place of the provider.

## Operations

| op | returns |
|---|---|
| `value` | the stored value of one cell |
| `calc` | arithmetic over cells and ranges: `+ - * / ^`, SUM AVERAGE MIN MAX COUNT MEDIAN STDEV ABS ROUND SQRT POWER LN EXP PRODUCT. Parsed to an AST and checked against a whitelist; nothing else is evaluated |
| `query` | filter a table (`=`, `!=`, `>`, `>=`, `<`, `<=`, `contains`), then sum, count, average, median, min, max, stdev, first, address or cells; with `group_by` and `pick`, the group with the largest or smallest total |
| `precedents`, `dependents`, `inputs`, `typed` | graph questions: what a cell reads, what reads it, the typed-in numbers behind it, typed numbers in a range |
| `whatif` | recalculate with new inputs (LibreOffice) and read a cell, or list every other cell that changes |
| `audit` | cells the deterministic lint flags: override, inconsistent, literal, error, empty_ref |
| `need` | the model asks for more cells before it commits |

The same operations are MCP tools that need no model: `query_table`, `calculate`, `audit_workbook`, next to the existing
`trace_cell` and `whatif`. `ask_workbook` runs the whole flow and needs `CELLPROSE_MODEL` or a `model` argument, plus the
provider's API key in the server's environment. `workbook_slice` and `run_plan` split that flow so the client's own model
writes the plan: `workbook_slice` returns the slice `ask` would send, and `run_plan` runs one operation per id (every
operation above except `need`, at most 50 a call) and returns the results, with no model key on the server.

## What it does not do

- It answers questions about a workbook; it does not explain, judge or summarise. Those questions get no operation
  (the plan says `need`, or gives its own answer).
- Values are the ones stored in the file. A file saved without cached values is recalculated with LibreOffice when
  `soffice` is on the path, and `whatif` always needs it.
- The store is a pickle cache in your user directory. Do not point `CELLPROSE_CACHE` at a folder other people can write.
- Explicit calculation, typed-cell, and query ranges use a one-million-cell operation budget. A calculation with
  multiple ranges shares that budget across them. Narrow the requested ranges if the operation refuses.
- Dependency tracing indexes single-cell references directly. It expands at most 250,000 additional entries from
  multi-cell ranges across the workbook and keeps the remaining ranges as rectangles, which it finds by position.
- `inputs` lists every typed number the cell depends on, with no size limit.
- Tracing follows array formulas: every cell of the array counts as computed by the formula in its first cell, and an
  array cell with no stored result is reported as missing, not read as a blank. A result is empty text only when the
  file stores it (an empty `<v>`); a text-typed cell without one is missing. For an array too large to list, the
  dependents name only its cells that hold a value or that a formula refers to directly.
  Tracing does not follow Excel data tables (`{=TABLE(...)}`).
- Strict-mode calculations require at least one numeric workbook input. Blank cells skipped by aggregates supply no
  evidence, while a stored zero counts as a numeric input.
- Operations do not cover pivot tables, charts, conditional formatting, `INDIRECT` or `OFFSET` resolution.

## Evidence

The design comes from earlier research (experiments E40 to E44, in a private development repository): on 16
private held-out workbooks, plan-and-execute cost 0.29 to 0.46 times the strongest XLSX agent built for the study per
correct answer at list price, at equal or higher accuracy. That study's limits stand: our own benchmark, one session, one
repeat on the strong models, accuracy differences within the spread. The release's own pre-registered run (E45, [PROTOCOL_04.md](PROTOCOL_04.md)) used a new private set of 16 workbooks and
127 questions, 4 models and 2 repeats. `ask` cost 0.23 to 0.42 times the strongest XLSX agent we built per correct answer at
list price (0.27 to 0.46 billed), and was no more than 0.4 points less accurate on any model. One pre-registered gate was
missed: GPT-6 Luna scored 97.6%, under the 98% bar. Limits: we wrote the set, some of its ground truth comes from the same code `ask` runs, it has no explanation or judgment questions,
one session, two repeats, and the baseline agent is our own. 170 unscored calls were started on the set before the digest was posted and set aside (see the E45 deviation note). Details in `experiments/E45-04-heldout.md`.
