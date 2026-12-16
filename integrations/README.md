# Integrations

Thin adapters that put Cellprose where people already load spreadsheets. Each is its own package, depends on
`cellprose`, and is tested in CI (`.github/workflows/ci.yml`, job `integrations`).

| Package | What it does |
|---|---|
| [`markitdown-cellprose`](markitdown-cellprose/) | MarkItDown plugin: `markitdown --use-plugins book.xlsx` writes Cellprose instead of plain tables |
| [`langchain-cellprose`](langchain-cellprose/) | `CellproseLoader`, a LangChain document loader (whole workbook or one Document per sheet), and `CellproseSplitter`, which splits by sheet or region and keeps formulas with their tables; `workbook_tools()` gives agents `ask_workbook`, `query_table`, `calculate` and `audit_workbook` (needs cellprose 0.4) |
| [`llama-index-readers-cellprose`](llama-index-readers-cellprose/) | `CellproseReader`, a LlamaIndex reader that also plugs into `SimpleDirectoryReader`, and `workbook_tools()`, the same four agent tools as LlamaIndex `FunctionTool`s (needs cellprose 0.4) |

All three default to `recalc="never"`, so they never start LibreOffice; formulas without cached values print as `?`.
`split_sheets` is copied into the LangChain and LlamaIndex packages so each installs on its own; keep the copies equal.

All three are on PyPI. A version tag publishes them through `.github/workflows/release.yml` after `cellprose`
itself; an adapter whose version is already on PyPI is skipped, so bump its version to ship a change.
