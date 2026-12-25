# Hugging Face

Two things are published from here. The library itself stays on PyPI and npm.

| Folder | Hugging Face repo type | Contents |
|---|---|---|
| `static-space/` | Space (static, free) | The same demo running entirely in the browser: the repo's JS writer plus js-tiktoken (`o200k_base`). Build with `npm install && npm run build`, upload `dist/` |
| `space/` | Space (Gradio, needs a paid HF plan) | Upload a workbook, see the Cellprose text and its token count next to CSV, Markdown and the raw file's XML |
| `build_dataset.py`, `dataset/` | Dataset | 57 redistributable benchmark workbooks, their Cellprose conversions, questions, and the conformance kit |

The Space installs `cellprose==0.4.0` from PyPI. Update the pin in `space/requirements.txt` when a new version ships.

## Publish

Needs a Hugging Face account and a write token (`HF_TOKEN`). Replace `ORG` with the user or organisation name.

```bash
pip install -U huggingface_hub pillow tiktoken
hf auth login                                   # or export HF_TOKEN=...

# Static Space (free)
(cd hf/static-space && npm install && npm run build)
hf repo create ORG/cellprose --repo-type space --space-sdk static
hf upload ORG/cellprose hf/static-space/dist . --repo-type space

# Gradio Space instead (Gradio Spaces need a paid plan)
# hf repo create ORG/cellprose --repo-type space --space-sdk gradio
# hf upload ORG/cellprose hf/space . --repo-type space

# Dataset
python hf/build_dataset.py /tmp/cellprose-dataset
hf repo create ORG/cellprose-benchmark --repo-type dataset
hf upload ORG/cellprose-benchmark /tmp/cellprose-dataset . --repo-type dataset
```

## Claims

Both cards say what token counts were measured on (tiktoken `o200k_base`, not Claude's tokenizer), that CSV and Markdown are values-only baselines, and that the benchmark metric is cost per correct answer, with the baseline and workbook set stated on cellprose.com/benchmarks. Keep it that way when editing them.

## Licences

Only workbooks with a redistribution-friendly licence are in the dataset (see the docstring in `build_dataset.py`). The 14 generated workbooks are labelled CC BY 4.0 in the dataset; change `OWN_LICENCE` if you prefer another.
