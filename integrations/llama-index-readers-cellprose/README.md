# llama-index-readers-cellprose

A LlamaIndex reader that loads `.xlsx` and `.xlsm` workbooks as [Cellprose](https://cellprose.com) text, keeping
formulas, cell addresses and every sheet in valid Markdown.

```bash
pip install llama-index-readers-cellprose
```

```python
from llama_index.core import SimpleDirectoryReader
from llama_index.readers.cellprose import CellproseReader

docs = CellproseReader().load_data("book.xlsx")              # one Document per workbook
docs = CellproseReader(mode="sheet").load_data("book.xlsx")  # one per sheet, metadata["sheet"] set
docs = SimpleDirectoryReader("data", file_extractor={".xlsx": CellproseReader()}).load_data()
```

## Tools for agents (0.2, needs cellprose 0.4)

```python
from llama_index.readers.cellprose import workbook_tools
tools = workbook_tools("model.xlsx", llm=llm)   # ask_workbook, query_table, calculate, audit_workbook
tools = workbook_tools("model.xlsx")            # no LLM: the three exact tools only
```

`ask_workbook` has your LLM write a plan from a small Cellprose slice, and the engine runs the plan on the whole
workbook. The other tools need no model. Pass the list to any LlamaIndex agent, such as `FunctionAgent(tools=tools, llm=llm)`.
The benchmark of `ask` (cellprose repository, `experiments/E45`) used the Anthropic and OpenAI SDKs directly, so it backs
the engine and its prompt, not this wrapper or LlamaIndex's LLM classes.
