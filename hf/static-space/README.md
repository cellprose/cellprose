---
title: Cellprose
emoji: 📊
colorFrom: green
colorTo: gray
sdk: static
pinned: false
license: apache-2.0
short_description: See a spreadsheet as Cellprose text, with token counts
---

# Cellprose demo

Open an `.xlsx` workbook and see it as [Cellprose](https://cellprose.com) text (`.sheet.md`), with its token count next to CSV, Markdown and the raw file's XML. It runs entirely in your browser; the file is not uploaded.

- Tokens are counted with `o200k_base` (an OpenAI tokenizer). Claude's tokenizer is not public, so Claude's counts differ.
- CSV and Markdown are naive values-only baselines with no formulas or formats. Cellprose carries formulas, formats, merges, names and comments, so it is often *larger* than CSV.
- Token count is not the benchmark's metric, which is cost per correct answer. See [cellprose.com/benchmarks](https://cellprose.com/benchmarks) for what each figure was measured on and compared against.

Source: <https://github.com/cellprose/cellprose> (`hf/static-space`).
