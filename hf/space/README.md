---
title: Cellprose
emoji: 📊
colorFrom: green
colorTo: gray
sdk: gradio
sdk_version: 6.34.0
app_file: app.py
pinned: false
license: apache-2.0
short_description: See a spreadsheet as Cellprose text, with token counts
---

# Cellprose demo

Upload an `.xlsx` workbook and see it as [Cellprose](https://cellprose.com) text (`.sheet.md`), with its token count next to CSV, Markdown and the raw file's XML.

What the numbers mean:

- Tokens are counted with `o200k_base` (an OpenAI tokenizer), offline. Claude's tokenizer is not public, so Claude's counts differ.
- CSV and Markdown are naive values-only baselines with no formulas or formats. Cellprose carries formulas, formats, merges, names and comments, so it is often *larger* than CSV. What it buys is questions about formulas answered correctly.
- "Raw .xlsx XML" is the text inside the zip (the file itself is binary).
- Token count is not the benchmark's metric. The benchmark measures cost per correct answer; see [cellprose.com/benchmarks](https://cellprose.com/benchmarks) for what each figure was measured on and compared against.

The library is on PyPI (`pip install cellprose`) and npm. Source: <https://github.com/cellprose/cellprose>. The example workbooks are synthetic and ship with the repository.
