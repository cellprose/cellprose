# Integrations

Cellprose ships four things agents can use today:

| Piece | What it gives an agent | Where |
| --- | --- | --- |
| `cellprose` CLI and Python library | Convert any .xlsx/.xlsm to Cellprose text; since 0.4, `ask` and `audit` | `src/cellprose/` |
| MCP server (`cellprose-mcp`, or `cellprose mcp`) | Tools: `index_workbook`, `read_ranges`, `find_cells`, `trace_cell`, `whatif` (the kit the benchmark measured), plus `list_sheets`, `read_workbook`, `outline_workbook`, `write_cells`; since 0.4, the exact engine tools `query_table`, `calculate`, `audit_workbook` and `ask_workbook`; `workbook_slice` and `run_plan` for plan-and-execute with the client's own model | `src/cellprose/mcp_server.py` |
| Agent skill | Teaches a model to read the format, and bundles a converter script | `skills/cellprose/` |
| Framework adapters | MarkItDown plugin; LangChain loader, splitter and `workbook_tools()`; LlamaIndex reader and `workbook_tools()` | `integrations/` |

## Install

```bash
pip install "cellprose[mcp]"       # from PyPI; use pip install -e ".[mcp]" from a clone to develop
```

LibreOffice is optional. With it installed, files without cached formula values get computed, and `write_cells` can report what an edit changed.

## CLI

```bash
cellprose encode model.xlsx                      # writes model.sheet.md
cellprose encode model.xlsx -o - --sheet "P&L"   # one sheet to stdout
cellprose encode big.xlsx --max-rows 100         # compact profile for long tables
cellprose check model.sheet.md                   # parse and validate, exit 1 on error
cellprose decode model.sheet.md -o rebuilt.xlsx  # a rebuild in a new file; refuses if rebuilt.xlsx exists (add --overwrite to replace it)
cellprose decode model.sheet.md -o rebuilt.xlsx --recalc auto   # also cache formula values with LibreOffice (may rewrite formats)
cellprose audit model.xlsx                       # overrides, broken patterns, hard-coded numbers, errors; no model call
cellprose ask model.xlsx "Total revenue in 2027?" --model anthropic:claude-haiku-5-5   # one model call plans, the engine computes
```

`ask` needs the provider's SDK and API key (`anthropic:<model>` or `openai:<model>`). How it works, and the pre-registered
results with their limits: [docs/ENGINE.md](docs/ENGINE.md).

## MCP server

**Claude Code:**

```bash
claude mcp add cellprose -e CELLPROSE_ROOT="$HOME/work" -- cellprose-mcp
```

**Claude Desktop, Cursor, or any client that takes a JSON config:**

```json
{
  "mcpServers": {
    "cellprose": {
      "command": "cellprose-mcp",
      "env": { "CELLPROSE_ROOT": "/Users/you/work" }
    }
  }
}
```

`cellprose mcp` is the same server as `cellprose-mcp` (it is what `uvx --with "mcp>=1.2" cellprose mcp` runs). `CELLPROSE_ROOT` is optional. When set, the server only touches files inside that folder; when it is not set, the server can read and write any .xlsx/.xlsm the user can, so set it when the agent reads files you did not write.

| Tool | Read-only | What it does |
| --- | --- | --- |
| `index_workbook(path)` | yes | Start here. Each sheet's used range, then every region with its size, formula count and first row; about 30 tokens a region |
| `read_ranges(path, ranges, formats=false)` | yes | Up to 20 A1 ranges (`Sheet1!A1:F40`) in one call, as Cellprose tables with their fill-range formulas |
| `find_cells(path, text, sheet?)` | yes | Cells whose text contains `text`, each with the values to its right |
| `trace_cell(path, cell, dependents=false, transitive=false)` | yes | A formula's inputs, or the cells that read it, merged into ranges |
| `list_sheets(path)` | yes | Each sheet's used range, blocks, formula count and approximate token size |
| `outline_workbook(path)` | yes | Index plus every region with long ones cut to their first and last rows |
| `read_workbook(path, sheet?, cell_range?, max_rows=200)` | yes | The workbook, one sheet or one range as Cellprose |
| `write_cells(path, edits, output_path?, overwrite=false)` | no | Sets values or formulas, saves a copy (`<name>.edited.xlsx`) by default (the original changes only with `overwrite=true`, never through `output_path`), recalculates, and lists every other cell whose value changed |
| `whatif(path, cell, value? / factor?)` | yes | Tries a change without saving: recalculates with LibreOffice and lists every other cell whose value would change. Reports an error naming LibreOffice if it is missing |
| `query_table(path, table, agg="count", column?, where?, group_by?, pick?)` | yes | Filters and aggregates a table's rows exactly (0.4), without reading them |
| `calculate(path, expr)` | yes | Exact arithmetic over cells and ranges, e.g. `SUM(Sheet1!B2:B9)` (0.4) |
| `audit_workbook(path, check?, sheet?)` | yes | Overrides, inconsistent formulas, hard-coded literals, errors and references to empty cells (0.4) |
| `ask_workbook(path, questions, model?)` | yes | One model call writes a plan from a small slice; the engine runs it on the whole workbook (0.4). Needs `model` or `CELLPROSE_MODEL`, and that provider's SDK and API key in the server's environment |
| `workbook_slice(path, questions)` | yes | The question-aware Cellprose slice `ask_workbook` sends its model (an index of every sheet and region, then the regions the questions point to). Pass the questions word for word |
| `run_plan(path, plan)` | yes | Runs one engine operation per id (`value`, `calc`, `query`, `precedents`, `inputs`, `dependents`, `typed`, `whatif`, `audit`) on the whole workbook and returns `{id: result}`, or `{id: {"error": ...}}` for one that failed; at most 50 operations a call |

`index_workbook`, `read_ranges`, `find_cells`, `trace_cell` and `whatif` return what the benchmark's
"Cellprose with its own tools" arm saw, except that the text says `read_ranges` where the arm's tool was `read_range`, and
`trace_cell` is compact (addresses merged into ranges, no values; read values with `read_ranges`). The cost and accuracy
claims apply to a model that sticks to this lean kit; `read_workbook`, `outline_workbook` and `list_sheets` are not
what the arm had (Addendum A in `benchmarks/RESULTS.md`; `tests/test_mcp.py` checks it). In that arm
the index was in the first message; with the server, the model calls `index_workbook` first, which adds one turn.

The 0.4 engine tools were measured separately, in a pre-registered run on a private set: `ask` cost 0.23 to 0.42 times
the strongest XLSX agent we built per correct answer, at accuracy within 0.4 points, and missed one accuracy gate
([docs/ENGINE.md](docs/ENGINE.md), `experiments/E45-04-heldout.md`).

`workbook_slice` and `run_plan` let the client's own model do what `ask_workbook` does, with no model key on the server:
call `workbook_slice` once with all the questions, then send one `run_plan` with an operation for every question that
needs computing, and answer from the results. The published cost figures above are for `ask`, not for this split.

Works with MCP Python SDK 1.x and 2.x.

## Framework adapters

```bash
pip install markitdown-cellprose langchain-cellprose llama-index-readers-cellprose
```

```python
from langchain_cellprose import CellproseLoader, workbook_tools
docs = CellproseLoader("model.xlsx").load()
tools = workbook_tools("model.xlsx", model=chat_model)      # ask_workbook, query_table, calculate, audit_workbook

from llama_index.readers.cellprose import CellproseReader, workbook_tools
docs = CellproseReader().load_data("model.xlsx")
tools = workbook_tools("model.xlsx", llm=llm)               # the same four, as FunctionTools
```

Without a model, `workbook_tools()` gives only the three exact tools. See [integrations/README.md](integrations/README.md).

## Agent skill

Copy `skills/cellprose/` into:

- **Claude Code:** `.claude/skills/` in a project, or `~/.claude/skills/` for every project.
- **Other agents that support skills:** their skills folder.

The skill triggers on spreadsheet tasks, explains how to read the format, and runs `scripts/cellprose_encode.py`. That script uses the installed package, or a vendored copy if the package isn't installed, so it only needs `openpyxl`.

After changing `src/cellprose/`, refresh the vendored copy:

```bash
cp src/cellprose/{__init__,_sparse,reader,writer,recalc,cli,gitflow,tools}.py skills/cellprose/scripts/_vendor/cellprose/
```

## Verified

The automated tests (`pytest`) pass: 20 tests, against MCP SDK 1.30 and 2.2. They cover the writer, the stdio MCP tools, folder restriction, and edit impact.

Two manual checks were also run with Claude Code (Sonnet), October 2026:

| Check | Question | Result | Cost |
| --- | --- | --- | --- |
| MCP server | "Which bookings months are typed-in overrides, and what changes if growth rises to 5%?" | Found both overrides (May, Sep) and listed exactly the 20 cells the benchmark's ground truth expects | 2 turns, $0.02 |
| Skill | "If someone raises the Upside growth assumption, does Y5 free cash flow change?" | Triggered the skill by itself and answered correctly: no, because the Base scenario is selected via `CHOOSE`. Its estimate if Upside were selected (~535k) matched the recalculated value (534,997) | 4 turns, $0.08 |
