"""Cellprose demo: upload a workbook, see it as Cellprose text and how many tokens each representation takes.

What the numbers are (shown in the UI too):
  * Tokens are counted offline with tiktoken's o200k_base (an OpenAI tokenizer). Claude's tokenizer is not
    public, so Claude's real counts differ.
  * "CSV" and "Markdown" are naive values-only baselines: no formulas, no formats.
  * "Raw .xlsx XML" is the text inside the .xlsx zip (sheet XML, shared strings, styles, workbook), which is what
    a model reads if it is given the file's internals. The .xlsx itself is binary and has no token count.
  * Token count is not cost per correct answer, which is what the Cellprose benchmark measures.
"""
from __future__ import annotations

import csv
import io
import tempfile
import zipfile
from pathlib import Path

import gradio as gr

from cellprose import dumps
from cellprose.stats import TOKENIZER, counter, to_csv, to_markdown

MAX_BYTES = 5 * 1024 * 1024          # uploads are untrusted; keep the Space small and fast
MAX_XML_BYTES = 50 * 1024 * 1024     # uncompressed XML cap, guards against zip bombs
count = counter()


def raw_xml(path: Path) -> str:
    """Concatenate the XML parts of an .xlsx, refusing a zip that expands past MAX_XML_BYTES."""
    parts, total = [], 0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.filename.endswith((".xml", ".rels")) or info.filename.startswith("docProps/"):
                continue
            total += info.file_size
            if total > MAX_XML_BYTES:
                raise ValueError("workbook expands to more than 50 MB of XML")
            parts.append(z.read(info).decode("utf-8", "replace"))
    return "\n".join(parts)


def convert(upload):
    if upload is None:
        raise gr.Error("Upload an .xlsx file or pick an example.")
    path = Path(upload if isinstance(upload, str) else upload.name)
    if path.stat().st_size > MAX_BYTES:
        raise gr.Error("File is over 5 MB; try a smaller workbook or use the cellprose package locally.")
    try:
        texts = {"Cellprose": dumps(path), "CSV (values only)": to_csv(path),
                 "Markdown (values only)": to_markdown(path), "Raw .xlsx XML": raw_xml(path)}
    except Exception as e:  # bad file: say so in one line, no traceback
        raise gr.Error(f"Could not read {path.name} as a workbook: {type(e).__name__}: {e}")
    base = count(texts["Cellprose"])
    rows = []
    for k, t in texts.items():
        n = count(t)
        rows.append([k, len(t), n, "-" if k == "Cellprose" else f"{(n - base) / base * 100:+.1f}%"])
    note = (f"Tokens: {TOKENIZER} (OpenAI, counted offline); Claude's counts differ. The .xlsx file is "
            f"{path.stat().st_size:,} bytes. CSV and Markdown carry values only (no formulas or formats); "
            "Cellprose carries formulas, formats, merges, names and comments. Fewer tokens is not the same as a "
            "cheaper correct answer: the benchmark's metric is cost per correct answer, see cellprose.com/benchmarks.")
    out = Path(tempfile.mkdtemp()) / (path.stem + ".sheet.md")
    out.write_text(texts["Cellprose"], encoding="utf-8")
    return texts["Cellprose"], rows, note, str(out)


with gr.Blocks(title="Cellprose") as demo:
    gr.Markdown("# Cellprose demo\nUpload an `.xlsx` workbook to see it as [Cellprose](https://cellprose.com) text, "
                "and how many tokens that takes next to CSV, Markdown and the raw file's XML. "
                "The server keeps a temporary copy of each upload and result, so do not upload confidential files.")
    f = gr.File(label="Workbook (.xlsx, up to 5 MB)", file_types=[".xlsx", ".xlsm"])
    examples_dir = Path(__file__).parent / "examples"
    if examples_dir.is_dir():
        gr.Examples(examples=sorted(str(p) for p in examples_dir.glob("*.xlsx")), inputs=f)
    go = gr.Button("Convert", variant="primary")
    table = gr.Dataframe(headers=["Representation", "Characters", "Tokens", "Tokens vs Cellprose"], interactive=False)
    note = gr.Markdown()
    text = gr.Code(label="Cellprose (.sheet.md)", language="markdown", lines=24)
    dl = gr.File(label="Download .sheet.md")
    go.click(convert, f, [text, table, note, dl])
    f.upload(convert, f, [text, table, note, dl])

if __name__ == "__main__":
    demo.launch()
