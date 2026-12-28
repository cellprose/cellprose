"""Command line: `cellprose encode book.xlsx`, `decode book.sheet.md`, `check book.sheet.md`, `stats book.xlsx`, `mcp` (the MCP
server), and the git helpers `textconv`, `pre-commit` and `git-setup`."""
from __future__ import annotations

import argparse
import os
import stat
import sys
import tempfile
from pathlib import Path

from . import ParseError, __version__, dumps, load_file


def _same_file(a: Path, b: Path) -> bool:
    """True when both paths name one file: `..` segments, symlinks, hard links and (where the filesystem folds case) case."""
    try:
        if a.exists() and b.exists():
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _plan(files: list[Path], output: Path | None, derive, *, overwrite: bool) -> list[tuple[Path, Path]]:
    """Pair each input with its output and check every pair before anything is written, so a batch either starts
    clean or does nothing. Refuses: an output that is one of the inputs (never allowed, even with --overwrite); two
    inputs with the same output; an existing output unless `overwrite`."""
    pairs = [(f, output or derive(f)) for f in files]
    for f, out in pairs:
        for g in files:
            if _same_file(out, g):
                raise FileExistsError(f"{out} is also an input file ({g}); refusing to write over it")
    for i, (f, out) in enumerate(pairs):
        for g, other in pairs[:i]:
            if _same_file(out, other):
                raise FileExistsError(f"{g} and {f} would both write {out} (same output); rename one or pass -o for each run")
    if not overwrite:
        for f, out in pairs:
            if os.path.lexists(out):
                raise FileExistsError(f"{out} already exists, so {f} was not decoded; nothing was written. "
                                      "Write somewhere new with -o NEW.xlsx, or pass --overwrite to replace it")
    return pairs


def _atomic(out: Path, write, *, overwrite: bool) -> None:
    """Build the file beside `out` under a temporary name, then move it into place, so a failure part-way leaves any
    existing `out` as it was. Without `overwrite` the move fails if `out` appeared in the meantime."""
    if overwrite and os.path.lexists(out):
        # Replacing a file by rename would swap a symlink for a plain file, fail across filesystems, and replace a pipe,
        # a device or the target of /dev/stdout with a file nobody reads. Resolve links first, and write straight
        # through to anything that is not a regular file (as 0.4.0 did).
        real = Path(os.path.realpath(out))
        special = str(out).startswith(("/dev/", "/proc/")) or (real.exists() and not real.is_file())
        if special:
            write(out)
            return
        out = real
    fd, tmp_name = tempfile.mkstemp(prefix=".cellprose-", suffix=out.suffix or ".tmp", dir=out.resolve().parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        write(tmp)
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
        if overwrite:
            try:
                existing = out.lstat().st_mode
            except FileNotFoundError:
                pass
            else:
                if stat.S_ISREG(existing):
                    mode = existing & 0o777
        os.chmod(tmp, mode)
        if overwrite:
            os.replace(tmp, out)
        else:
            try:
                os.link(tmp, out)           # fails if `out` exists
            except FileExistsError:
                raise FileExistsError(f"{out} already exists, so nothing was written there") from None
            except OSError:                 # filesystem without hard links: reserve the name exclusively, then replace our own placeholder
                try:
                    os.close(os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
                except FileExistsError:
                    raise FileExistsError(f"{out} already exists, so nothing was written there") from None
                try:
                    os.replace(tmp, out)
                except BaseException:
                    out.unlink(missing_ok=True)
                    raise
    finally:
        tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. A bad file or a failed git call is a one-line error and exit status 1, not a traceback."""
    import subprocess
    import zipfile
    from openpyxl.utils.exceptions import InvalidFileException
    try:
        return _main(argv)
    except ParseError as e:
        print(f"error: {e}", file=sys.stderr)
    except subprocess.CalledProcessError as e:
        print(f"error: {' '.join(map(str, e.cmd))} failed: {(e.stderr or '').strip()}", file=sys.stderr)
    except FileExistsError as e:
        print(f"error: {e}", file=sys.stderr)
    except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile, InvalidFileException) as e:     # missing file, zip bomb, bad zip, undecodable text
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
    return 1


def _main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cellprose", description="Convert spreadsheets to Cellprose (.sheet.md).")
    p.add_argument("--version", action="version", version=f"cellprose {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("encode", help="write .xlsx files as .sheet.md")
    e.add_argument("files", nargs="+", type=Path)
    e.add_argument("-o", "--output", type=Path, help="output file (one input) or '-' for stdout")
    e.add_argument("--sheet", action="append", help="only this sheet (repeatable)")
    e.add_argument("--range", dest="cell_range", help="only this A1 range, e.g. A1:F40")
    e.add_argument("--max-rows", type=int, help="elide regions longer than this (compact profile)")
    e.add_argument("--recalc", choices=["auto", "always", "never"], default="auto")
    d = sub.add_parser("decode", help="write .sheet.md files as .xlsx")
    d.add_argument("files", nargs="+", type=Path)
    d.add_argument("-o", "--output", type=Path, help="output file (one input only)")
    d.add_argument("--overwrite", action="store_true",
                   help="replace an output that already exists (never allowed for an input file). Without it, decode refuses, "
                        "so `decode model.sheet.md` cannot replace the model.xlsx it came from")
    d.add_argument("--recalc", choices=["auto", "always", "never"], default="never",
                   help="pass the result through LibreOffice so formulas have cached values (it may rewrite formats)")
    c = sub.add_parser("check", help="validate .sheet.md files without writing anything")
    c.add_argument("files", nargs="+", type=Path)
    t = sub.add_parser("textconv", help="print a workbook as Cellprose text for `git diff` (used by the diff driver)")
    t.add_argument("file", type=Path)
    st = sub.add_parser("stats", help="compare a workbook's size as Cellprose vs CSV and Markdown (chars and tokens)")
    st.add_argument("files", nargs="+", type=Path)
    st.add_argument("--no-tokens", action="store_true", help="characters only (no tiktoken needed)")
    st.add_argument("--json", action="store_true", help="machine-readable output")
    k = sub.add_parser("ask", help="answer questions about a workbook: one model call writes a plan, the engine runs it exactly")
    k.add_argument("file", type=Path)
    k.add_argument("questions", nargs="+")
    k.add_argument("--model", default="anthropic:claude-haiku-5-5", help="anthropic:<model> or openai:<model> (needs that SDK and its API key)")
    k.add_argument("--json", action="store_true", help="machine-readable output, including the operations that ran")
    k.add_argument("--strict", action="store_true", help="only answers computed from workbook cells are returned (refuses the model's own answers and literal-only results)")
    u = sub.add_parser("audit", help="list typed-in overrides, broken formula patterns, hard-coded literals and errors (no model call)")
    u.add_argument("file", type=Path)
    sub.add_parser("pre-commit", help="write and stage a .sheet.md beside each staged .xlsx (used by the git hook)")
    g = sub.add_parser("git-setup", help="configure this repository: diff driver, .gitattributes and pre-commit hook")
    g.add_argument("--no-hook", action="store_true", help="only set up the diff driver")
    sub.add_parser("mcp", help="run the MCP server over stdio (same as `cellprose-mcp`; needs `pip install cellprose[mcp]`)")
    a = p.parse_args(argv)

    if a.cmd == "mcp":
        try:
            from .mcp_server import main as mcp_main
        except ImportError as e:
            print(f"error: the MCP server needs the MCP SDK: pip install 'cellprose[mcp]' ({e})", file=sys.stderr)
            return 1
        mcp_main()
        return 0

    if a.cmd in ("ask", "audit"):
        try:
            from . import engine as _engine      # absent from the skill's vendored copy of the package
        except ImportError:
            print(f"error: `cellprose {a.cmd}` needs the full package: pip install cellprose", file=sys.stderr)
            return 1
    if a.cmd == "ask":
        import json
        from .engine import ask
        from .engine.providers import get_provider
        res = ask(a.file, a.questions, get_provider(a.model), strict=a.strict)
        if a.json:
            print(json.dumps({"answers": res.answers, "model_calls": res.rounds, "input_tokens": res.input_tokens,
                              "output_tokens": res.output_tokens, "sources": res.sources, "operations": res.trace}, indent=2, default=str))
        else:
            for q in res.questions:
                note = {"model": "  [model's own answer, not computed from the workbook]",
                        "literal": "  [computed from numbers in the plan; no workbook cell was read]"}.get(res.sources.get(q["id"]), "")
                print(f"{q['q']}\n  {res.answers.get(q['id'], '(no answer: the plan failed twice; try a stronger model or ask differently)')}{note}")
            print(f"({res.rounds} model call(s), {res.input_tokens} input / {res.output_tokens} output tokens)", file=sys.stderr)
        return 0
    if a.cmd == "audit":
        from .engine import lint
        from .engine.model import load as load_model
        found = lint.lint(load_model(a.file))
        for f in found:
            print(f"{f['cell']}\t{f['kind']}\t{f['severity']}\t{f['detail']}")
        print(f"{len(found)} finding(s)", file=sys.stderr)
        return 0
    if a.cmd in ("textconv", "pre-commit", "git-setup"):
        from . import gitflow
        if a.cmd == "textconv":
            sys.stdout.reconfigure(encoding="utf-8", newline="\n")
            sys.stdout.write(gitflow.textconv(a.file))
            return 0
        if a.cmd == "pre-commit":
            return gitflow.precommit()
        for line in gitflow.setup(hook=not a.no_hook):
            print(f"set up {line}", file=sys.stderr)
        return 0
    if a.cmd == "stats":
        import json
        from . import stats
        out, status = [], 0
        for f in a.files:
            try:
                out.append((f, stats.compute(f, tokens=not a.no_tokens)))
            except RuntimeError as e:
                print(f"error: {e}", file=sys.stderr)
                return 1
            except Exception as e:
                print(f"{f}: {e}", file=sys.stderr)
                status = 1
        if a.json:
            print(json.dumps({str(f): r for f, r in out}, indent=2))
        else:
            print("\n\n".join(stats.render(str(f), r) for f, r in out))
        return status
    if a.cmd == "check":
        bad = 0
        for f in a.files:
            try:
                wb = load_file(f)
            except ParseError as e:
                print(f"{f}: {e}", file=sys.stderr)
                bad += 1
                continue
            for w in wb.warnings:
                print(f"{f}: warning: {w}", file=sys.stderr)
            print(f"{f}: ok ({len(wb.sheets)} sheets)", file=sys.stderr)
        return 1 if bad else 0
    if a.cmd == "decode":
        if a.output and len(a.files) > 1:
            p.error("-o works with a single input file")
        status = 0
        stem = lambda f: f.with_name(f.name.removesuffix(".sheet.md").removesuffix(".cellprose.md").removesuffix(".md") + ".xlsx")
        for f, out in _plan(a.files, a.output, stem, overwrite=a.overwrite):
            try:
                wb = load_file(f)
                _atomic(out, lambda tmp: wb.to_xlsx(tmp, recalc=a.recalc), overwrite=a.overwrite)
            except ParseError as e:
                print(f"{f}: {e}", file=sys.stderr)
                status = 1
                continue
            print(f"{f} -> {out}", file=sys.stderr)
        return status

    if a.output and len(a.files) > 1 and str(a.output) != "-":
        p.error("-o works with a single input file")
    to_stdout = bool(a.output and str(a.output) == "-")
    # An existing sidecar is regenerated on purpose (that is what encode is for); a workbook never is.
    pairs = [(f, None) for f in a.files] if to_stdout else _plan(a.files, a.output, lambda f: f.with_suffix(".sheet.md"), overwrite=True)
    for f, out in pairs:
        text = dumps(f, sheets=a.sheet, cell_range=a.cell_range, max_rows=a.max_rows, recalc=a.recalc)
        if to_stdout:
            sys.stdout.write(text)
            continue
        _atomic(out, lambda tmp: tmp.write_text(text, encoding="utf-8", newline="\n"), overwrite=True)
        print(f"{f} -> {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
