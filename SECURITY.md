# Security policy

## Supported versions

Security fixes go into the latest release of each package: `cellprose` on PyPI and npm, and the adapters
`markitdown-cellprose`, `langchain-cellprose` and `llama-index-readers-cellprose`.

## Reporting a vulnerability

Please don't open a public issue. Report it privately through GitHub:
[Report a vulnerability](https://github.com/cellprose/cellprose/security/advisories/new) (Security tab > Report a vulnerability).

Include what an attacker controls (for example a crafted `.xlsx` or `.sheet.md`, or a path given to the MCP server),
what happens, and the version. We aim to reply within 7 days and to agree a disclosure date with you.

## Scope worth knowing

- The readers parse untrusted files; they enforce limits on far cells, huge numbers and bad rows and columns.
  A file that gets past those limits, or makes the reader hang or use unbounded memory, is in scope.
- The MCP server can read and write any `.xlsx` the user can unless `CELLPROSE_ROOT` is set. Escaping
  `CELLPROSE_ROOT` is in scope; reaching files when it is unset is documented behaviour.
- `cellprose ask` sends a slice of the workbook to the model provider you choose. That is by design.
