# Cellprose

<!-- mcp-name: io.github.cellprose/cellprose -->
**Give a model a spreadsheet it can read, formulas included: all of it in one call for a small workbook, or an index and the ranges it asks for when the workbook is big.**

[![pypi cellprose](https://img.shields.io/pypi/v/cellprose?label=pypi%3A%20cellprose)](https://pypi.org/project/cellprose/)
[![pypi markitdown-cellprose](https://img.shields.io/pypi/v/markitdown-cellprose?label=pypi%3A%20markitdown-cellprose)](https://pypi.org/project/markitdown-cellprose/)
[![pypi langchain-cellprose](https://img.shields.io/pypi/v/langchain-cellprose?label=pypi%3A%20langchain-cellprose)](https://pypi.org/project/langchain-cellprose/)
[![pypi llama-index-readers-cellprose](https://img.shields.io/pypi/v/llama-index-readers-cellprose?label=pypi%3A%20llama-index-readers-cellprose)](https://pypi.org/project/llama-index-readers-cellprose/)
[![npm cellprose](https://img.shields.io/npm/v/cellprose?label=npm%3A%20cellprose)](https://www.npmjs.com/package/cellprose)

Cellprose (`.sheet.md`, or `.cellprose.md`) is an open plain-text format for Excel workbooks, built so a model can
read a spreadsheet correctly. You can put the whole text in the prompt, or give an agent tools that index the workbook
and read only the sections it needs. [Which to pick](https://github.com/cellprose/cellprose#two-ways-to-use-it) depends on the size of the workbook and the
question.

Try it without installing anything: the [demo on Hugging Face](https://huggingface.co/spaces/utkarshgaikwad/cellprose) shows a workbook as Cellprose with token counts, and the [benchmark workbooks](https://huggingface.co/datasets/utkarshgaikwad/cellprose-benchmark) (a redistributable subset, with conversions, questions and the conformance kit) let you check the results yourself.

## Why Cellprose

- **It keeps what CSV and MarkItDown drop.** Formulas, cell addresses, merged cells, number formats and named ranges.
- **Models score higher.** A mean score of 93.8–99.3% on 30 real-world workbooks (partial credit for list answers, so not the share answered exactly), against 65.9–84.1% for CSV, in a
  pre-registered run ([results and limits](https://github.com/cellprose/cellprose#what-the-benchmark-showed)).
- **It costs less per correct answer** than MarkItDown: 40–68% less (0.32–0.60 times as much) in the same run. Against CSV, cost per correct answer was mostly no different.
- **Workbooks render.** Every file is valid GitHub-Flavored Markdown, so on GitHub, in an editor or in any Markdown
  viewer a workbook shows up as real tables, with no Excel.
- **Workbooks get real code review.** The files diff line by line, so a changed formula shows up in a pull request.
- **It works for big workbooks too.** The MCP tools outline a workbook first, then read, find and trace only the
  ranges a question needs, so nothing has to be pasted whole.
- **It can answer for the model.** New in 0.4: `cellprose ask` and the `ask_workbook` MCP tool have one model call
  write a plan, and an exact engine runs it on the whole workbook, so counting, filtering, arithmetic and formula
  tracing are not done in the model's head. `audit` and `query_table` need no model at all, and `workbook_slice`
  plus `run_plan` let an MCP client's own model write the plan, with no model key on the server. See
  [docs/ENGINE.md](https://github.com/cellprose/cellprose/blob/main/docs/ENGINE.md); on our own pre-registered private set it cost 58–77% less (0.23 to 0.42 times) than the strongest XLSX agent we built per correct
  answer, with one accuracy gate missed (limits in [docs/ENGINE.md](https://github.com/cellprose/cellprose/blob/main/docs/ENGINE.md)).
- **It plugs into agents.** An MCP server, adapters for MarkItDown, LangChain and LlamaIndex, and a dependency-free
  npm writer.
- **The spec is open.** CC-BY-4.0, with a [conformance kit](https://github.com/cellprose/cellprose/blob/main/conformance/) so a second implementation can prove it
  matches.

![Cellprose cost per correct answer as a ratio to each baseline](https://raw.githubusercontent.com/cellprose/cellprose/main/docs/img/benchmark-run.png)

## What the benchmark showed

A pre-registered run on 11 Nov 2026: protocol, code and data frozen and the digest
[posted publicly](https://gist.github.com/Utkarsh-Gaikwad/216cc9dc28d31f4cf616f44e77324c82) before the first call.
Four models (Claude Haiku 5.5 and Sonnet 5.5, GPT-6 Luna and GPT-6.1 Sol), 3 repeats, every token priced as
uncached. Full tables: [benchmarks/RESULTS.md](https://github.com/cellprose/cellprose/blob/main/benchmarks/RESULTS.md).

- **Accuracy in one call.** On 30 real-world workbooks (163 questions), the workbook sent once as Cellprose got
  a mean score of 93.8–99.3% across the four models (list answers earn partial credit, so this is not the share answered exactly), against 65.9–84.1% for CSV and 70.0–85.7% for MarkItDown. The gap is in
  questions about formulas (trace, impact, hardcoded numbers), which CSV and MarkItDown cannot carry.
  *Limit: the questions are generated by rule from the workbooks, not written by their authors.*
- **Cheaper than MarkItDown.** Cellprose cost 0.32–0.60 times as much per correct answer, a win in 7 of 8
  model-and-corpus pairs; the eighth (Sonnet on SpreadsheetBench) is no difference under the 1-point accuracy rule.
  *Limit: 30 and 28 workbooks, so intervals are wide, Haiku's widest.*
- **Against CSV,** wins for Sonnet and Luna on the real-world set and for Haiku on SpreadsheetBench; the rest are no
  difference. *Limit: on SpreadsheetBench's value questions CSV already scores 83.5–99.7%.*
- **Against an agent that opens the `.xlsx` with a shell,** accuracy is within a few points on most models (up to 3.8 points lower for Cellprose on some), but the agent
  takes 3.5–4.6 turns per workbook call (each call carries a batch of that workbook's questions). Cellprose wins on cost for Sonnet on the real-world set; the other 14 of 16 comparisons are no
  difference. *Limit: one-shot and agent loops spend tokens differently; this compares what a user pays.*
- **No registered comparison was a loss, but that is not a guarantee of none.** Many were inconclusive, and the intervals around them still allow a loss. Run with Cellprose's own tools instead of a shell, an agent cost 0.29–0.79 times as
  much per correct answer as the shell agents, winning 14 of 24 comparisons (three overlapping views of the data, so the real-world set is counted twice)
  ([Addendum A](https://github.com/cellprose/cellprose/blob/main/benchmarks/RESULTS.md#addendum-a-cellprose-with-its-own-tools)). *Limit: that addendum was decided
  after the main results were seen; it was frozen and posted before its own first call.*

> Metrics: *score* is the mean of per-question scores, where a list answer earns partial credit; it is not the share of questions answered exactly. The per-arm tables average over questions, while the registered paired verdicts average over workbooks, so the two can differ. *Cost per correct answer* is the mean cost of a workbook call divided by the mean workbook score, not the dollars spent on one correct answer. *Turns* are counted per workbook call. Ratios compare list prices with every token uncached.
>
> Limits: 30 real-world and 28 SpreadsheetBench workbooks, 3 repeats, four models on one date, rule-generated questions, list prices checked 2026-11-11 with every token uncached; nothing pooled across models or corpora.
> Full list: [benchmarks/RESULTS.md](https://github.com/cellprose/cellprose/blob/main/benchmarks/RESULTS.md#limitations).

## What it looks like

```markdown
# Sheet: P&L

## A1:F4

#|A|B|C|D|E|F
-|-|-|-|-|-|-
1||Q1|Q2|Q3|Q4|Total
2|Units|1200|1296|1399.68|1511.65|5407.33
4|Revenue|54000|58320|62985.6|68024.4|243330
```
```formulas
C2:E2 = B2*(1+Growth)
B4:E4 = B2*B3
```

Formulas are written once per fill range, not once per cell, and every value keeps its address. The
[spec](https://github.com/cellprose/cellprose/blob/main/docs/SPEC.md) is CC-BY-4.0, with a [conformance kit](https://github.com/cellprose/cellprose/blob/main/conformance/) for other implementations.

## Use it

Everything below runs on your machine with no model and no key, except the last command.

```bash
pip install cellprose                   # add "cellprose[mcp]" for the MCP server, "cellprose[stats]" for `stats`
cellprose encode model.xlsx             # -> model.sheet.md
cellprose check model.sheet.md          # validate the text; writes nothing
cellprose decode model.sheet.md -o rebuilt.xlsx   # a rebuild (values, formulas, formats, merges, names), never your original
cellprose stats model.xlsx              # chars and tokens vs CSV and Markdown (needs the [stats] extra)
cellprose audit model.xlsx              # typed-in overrides, broken patterns, hard-coded numbers, errors (no model)
```

Model-assisted, sends content, may cost money: `ask` sends a slice of the workbook to the model provider you name. It needs that
provider's SDK (`pip install anthropic` or `pip install openai`) and API key.

```bash
cellprose ask model.xlsx "Total Q3 revenue?" --model anthropic:claude-haiku-5-5   # new in 0.4
```

`audit`, `ask` and the MCP tools keep a prepared copy of each workbook they read (formulas, values and a text rendering)
in `$CELLPROSE_CACHE/engine` when configured, otherwise in `$XDG_CACHE_HOME/cellprose/engine` or
`~/.cache/cellprose/engine`. Delete that folder to remove those copies; do it for workbooks
that hold sensitive data.

```python
import cellprose
text = cellprose.dumps("model.xlsx")    # put this in the prompt
```

### Two ways to use it

Pick by the size of the workbook and the question, not by habit. Both read the same text.

| | In the prompt | With its own tools (index first, pick sections) |
|---|---|---|
| **How** | `cellprose.dumps("model.xlsx")` and put the text in the message. | `claude mcp add cellprose -- cellprose-mcp` (same as `cellprose mcp`), or the hosted server at `https://tablient.com/v1/mcp` (POST only, needs an API key; see the [Tablient docs](https://tablient.com/docs#mcp)): `claude mcp add --transport http tablient https://tablient.com/v1/mcp --header "X-API-Key: $KEY"`. The agent gets an outline with `index_workbook`, then calls `read_ranges`, `find_cells`, `trace_cell`, `whatif` and `write_cells` for what it needs (the hosted server names them `index`, `read`, `find`, `trace` and `whatif`, plus `files` and `open_url`, and has no write tool). |
| **Use it when** | The workbook fits comfortably in the context window and you want a one-shot answer, for example in a pipeline. | The workbook is large or has many sheets; the question touches a few ranges; you need to trace a formula, try a what-if or edit; or you want to keep tokens down by not sending cells the question never needs. |
| **Avoid it when** | The text would crowd out the rest of the prompt, or most of it is irrelevant to the question. Send an index and a section instead. | A tiny workbook where one call is simpler than several turns. |
| **Measured (11 Nov 2026 run)** | Mean score 93.8–99.3% on 30 real-world workbooks (partial credit on lists); cost per correct answer 0.32–0.60 times MarkItDown's. | Cost per correct answer 0.29–0.79 times that of agents with a shell ([Addendum A](https://github.com/cellprose/cellprose/blob/main/benchmarks/RESULTS.md#addendum-a-cellprose-with-its-own-tools)). *Limit: decided after the main results were seen.* |

The choice between them is guidance; the benchmark did not test where the crossover in workbook size lies. See the
[guide](https://github.com/cellprose/cellprose/blob/main/site/guide/index.md#two-ways-to-use-it) and [INTEGRATIONS.md](https://github.com/cellprose/cellprose/blob/main/INTEGRATIONS.md).

**Where you already load spreadsheets** ([integrations/](https://github.com/cellprose/cellprose/blob/main/integrations/)):

| You use | Swap in |
|---|---|
| MarkItDown | `pip install markitdown-cellprose`, then `markitdown --use-plugins book.xlsx` |
| LangChain | `from langchain_cellprose import CellproseLoader` and `CellproseLoader("book.xlsx").load()`; for agents, `workbook_tools("book.xlsx", model=chat_model)` |
| LlamaIndex | `SimpleDirectoryReader("data", file_extractor={".xlsx": CellproseReader()})`; for agents, `workbook_tools("book.xlsx", llm=llm)` |

The `workbook_tools()` helpers (langchain-cellprose 0.3, llama-index-readers-cellprose 0.2, both need cellprose 0.4) give an
agent `ask_workbook`, `query_table`, `calculate` and `audit_workbook`.

`decode` writes a reconstruction of what the format carries, not your original: hidden rows, charts, pivots and styles are not carried. It refuses to write over an existing file (and never over an input); use a new `-o` name, or `--overwrite` to replace a file that is not an input. `encode` regenerates `model.sheet.md` each time and never writes over the workbook it reads (an `-o` that names any of its inputs is refused, including through `..`, symlinks and hard links). It does not protect an unrelated existing file that you name with `-o`, so give it a `.sheet.md` name. The MCP `write_cells` tool saves a copy by default and changes the original only when called with `overwrite=true`; an `output_path` that names the original is refused.

Formula cells with no cached value print as `?` unless LibreOffice is installed (`recalc="auto"`). A decoded
`.xlsx` has no cached values until Excel or LibreOffice opens it.

Status: package 0.5.0, file format v0.3 (0.4 added the engine and 0.5 hardened it; full files are unchanged, subset exports are labelled 0.4). Encode, decode,
recalculate and encode again gives byte-identical text on the benchmark workbooks and an edge-case set ([E14](https://github.com/cellprose/cellprose/blob/main/experiments/E14-decoder-roundtrip.md)).

> Cellprose was called Sheetmark until October 2026. Files with the old `sheetmark:` front-matter key still read.
> The `sheetmark` name on PyPI belongs to an unrelated project; install `cellprose`.

## Repository layout

| Folder | What's in it |
| --- | --- |
| `src/cellprose/` | The package: writer, reader, engine (`ask`, `audit`), CLI, MCP server |
| `integrations/` | MarkItDown plugin, LangChain loader and tools, LlamaIndex reader and tools |
| `skills/cellprose/` | Agent skill with a bundled converter |
| `docs/` | Design doc, spec, benchmark protocol, [git guide](https://github.com/cellprose/cellprose/blob/main/docs/XLSX_IN_GIT.md) |
| `benchmarks/` | Workbook sets, encoders, runners, scorer, all raw results |
| `experiments/` | One file per experiment, linked to the benchmark code and results |
| `conformance/`, `js/`, `viewer/`, `site/` | Conformance kit, JS writer, GitHub viewer, website |
| `tests/` | Python tests |

## Sponsor

Cellprose is free and open source. If it saves you time or tokens, you can sponsor its development on
[GitHub Sponsors](https://github.com/sponsors/Utkarsh-Gaikwad).

## Licence

Code, website and benchmark tooling are under [Apache-2.0](https://github.com/cellprose/cellprose/blob/main/LICENSE). The format specification
([docs/SPEC.md](https://github.com/cellprose/cellprose/blob/main/docs/SPEC.md)) and the [conformance kit](https://github.com/cellprose/cellprose/blob/main/conformance/) are under [CC-BY-4.0](https://github.com/cellprose/cellprose/blob/main/LICENSE-SPEC). The
name "Cellprose" is not licensed by either.

Created by Utkarsh Gaikwad.
