# Changelog

The package version and the file format version are separate. Full and compact files stay at file format v0.3. Subset files (`--sheet` or `--range`) are now written as format `0.4` with `profile: subset`, so a reader limited to 0.3 rejects them; see SPEC.md section 3.

## 0.5.0 (28 December 2026)

Changes that can break an existing script:

- `cellprose decode` no longer overwrites an existing file. Pass `--overwrite` to replace one. An output that is one of the inputs is never allowed.
- The MCP `write_cells` tool no longer changes the source workbook unless you pass `overwrite=true` (or choose an `output_path`, never both).
- Subset exports (`encode --sheet` or `--range`) are written as `cellprose: 0.4` with `profile: subset`. Tools that only read 0.3 will reject them, and `decode` refuses to turn them back into a workbook.
- `calc`, `query` and the `value` operation raise an error naming the cells when a formula has no saved result or a cell holds an Excel error such as `#N/A`, instead of skipping it or returning the error text. Recalculate first.
- `query` refuses an explicit range above 1,000,000 cells (`Data!A1:Z40001` worked in 0.4.0). Name the sheet or only the columns you need.

New:

- MCP tools `workbook_slice` and `run_plan`, so an agent can use its own model: read the slice for its questions, then send one plan. `run_plan` can be pinned to the revision `workbook_slice` described.
- `ask` answers say whether each answer was computed from workbook cells or written by the model, and name the cells read.
- Encoding warns when the text cannot be read back as the original.
- A static Hugging Face Space and dataset (`hf/`).

Fixed:

- Several crafted inputs that exhausted memory or ran for a very long time are now bounded: merge ranges, format profiles, worksheet ranges, huge powers and `ROUND` with a huge digits argument. Not everything is bounded: a small file with many large fill ranges (for example three `A1:A1000000 = 1` lines) can still take tens of seconds to load.
- Workbooks past 50,000 cells keep their dependency edges, return every typed input, and report missing array results.
- `stats` writes large numbers as plain decimals in the CSV and Markdown baselines, so token counts are correct.
- The "not carried" image count no longer depends on Pillow.
- Each workbook is prepared from a single revision snapshot, and reads no longer mutate state.
- `encode -o` writes through symlinks, named pipes and `/dev/stdout` as 0.4.0 did, and keeps a symlink in place.
- The site viewer escapes quotes in sheet names.

## 0.4.0 (16 December 2026)

Added the engine (`ask`, `query`, `calc`, `audit`). See [docs/ENGINE.md](docs/ENGINE.md).
