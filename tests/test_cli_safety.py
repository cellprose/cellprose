"""The CLI must never destroy a file it did not create (issue: `cellprose decode model.sheet.md` replaced model.xlsx).

All fixtures are disposable synthetic workbooks made in tmp_path. Every test that refuses an action checks the bytes of
the protected file afterwards, not only the exit status."""
import hashlib
import os
import sys

import openpyxl
import pytest

from cellprose.cli import main


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def book(tmp_path):
    """model.xlsx with a hidden row (a feature a rebuild would lose) and its model.sheet.md sidecar."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["A2"], ws["A3"] = "x", 5, "=A2*2"
    ws.row_dimensions[3].hidden = True
    x = tmp_path / "model.xlsx"
    wb.save(x)
    assert main(["encode", str(x)]) == 0
    return x


def run(capsys, *args):
    code = main([str(a) for a in args])
    return code, capsys.readouterr().err


@pytest.mark.parametrize("suffix", [".sheet.md", ".cellprose.md", ".md"])
def test_implicit_decode_refuses_to_replace_the_original(book, suffix, tmp_path, capsys):
    text = tmp_path / ("model" + suffix)
    if text != tmp_path / "model.sheet.md":
        text.write_bytes((tmp_path / "model.sheet.md").read_bytes())
    before = sha(book)
    code, err = run(capsys, "decode", text)
    assert code == 1 and "already exists" in err and "--overwrite" in err and "-o" in err
    assert sha(book) == before
    assert openpyxl.load_workbook(book).active.row_dimensions[3].hidden is True


def test_explicit_output_collision_is_refused(book, tmp_path, capsys):
    before = sha(book)
    code, err = run(capsys, "decode", tmp_path / "model.sheet.md", "-o", book)
    assert code == 1 and "already exists" in err
    assert sha(book) == before


def test_overwrite_flag_is_an_explicit_opt_in_for_other_files(book, tmp_path, capsys):
    target = tmp_path / "rebuilt.xlsx"
    target.write_bytes(b"old")
    code, _ = run(capsys, "decode", tmp_path / "model.sheet.md", "-o", target, "--overwrite")
    assert code == 0 and openpyxl.load_workbook(target).active["A2"].value == 5


def test_overwrite_flag_still_never_replaces_a_cli_input(book, tmp_path, capsys):
    md = tmp_path / "model.sheet.md"
    before = sha(md)
    code, err = run(capsys, "decode", md, "-o", md, "--overwrite")
    assert code == 1 and "input" in err and sha(md) == before


@pytest.mark.parametrize("alias", ["dotdot", "symlink", "hardlink"])
def test_aliases_of_the_original_are_caught(book, tmp_path, alias, capsys):
    sub = tmp_path / "sub"
    sub.mkdir()
    if alias == "dotdot":
        dest = sub / ".." / "model.xlsx"
    else:
        dest = sub / "alias.xlsx"
        if alias == "symlink":
            try:
                dest.symlink_to(book)
            except OSError:
                pytest.skip("symlinks unavailable")
        else:
            os.link(book, dest)
    before = sha(book)
    code, err = run(capsys, "decode", tmp_path / "model.sheet.md", "-o", dest)
    assert code == 1 and "already exists" in err and sha(book) == before


def test_symlinked_input_cannot_be_the_output(book, tmp_path, capsys):
    md = tmp_path / "model.sheet.md"
    link = tmp_path / "link.xlsx"
    try:
        link.symlink_to(md)
    except OSError:
        pytest.skip("symlinks unavailable")
    before = sha(md)
    code, err = run(capsys, "decode", md, "-o", link, "--overwrite")
    assert code == 1 and sha(md) == before


def test_batch_is_checked_before_anything_is_written(book, tmp_path, capsys):
    (tmp_path / "a.sheet.md").write_bytes((tmp_path / "model.sheet.md").read_bytes())
    b = tmp_path / "b.sheet.md"
    b.write_bytes((tmp_path / "model.sheet.md").read_bytes())
    existing = tmp_path / "b.xlsx"
    existing.write_bytes(b"precious")
    code, err = run(capsys, "decode", tmp_path / "a.sheet.md", b)
    assert code == 1 and existing.read_bytes() == b"precious"
    assert not (tmp_path / "a.xlsx").exists()


def test_two_inputs_with_the_same_output_stem_are_refused(book, tmp_path, capsys):
    (tmp_path / "model.cellprose.md").write_bytes((tmp_path / "model.sheet.md").read_bytes())
    (tmp_path / "model.xlsx").unlink()
    code, err = run(capsys, "decode", tmp_path / "model.sheet.md", tmp_path / "model.cellprose.md")
    assert code == 1 and "same output" in err
    assert not (tmp_path / "model.xlsx").exists()


def test_fresh_destination_reconstructs_and_leaves_original_untouched(book, tmp_path, capsys):
    before = sha(book)
    out = tmp_path / "fresh" / "rebuilt.xlsx"
    out.parent.mkdir()
    code, _ = run(capsys, "decode", tmp_path / "model.sheet.md", "-o", out)
    assert code == 0 and sha(book) == before
    ws = openpyxl.load_workbook(out).active
    assert (ws["A1"].value, ws["A2"].value, ws["A3"].value) == ("x", 5, "=A2*2")


def test_implicit_decode_works_when_no_xlsx_exists(book, tmp_path, capsys):
    book.rename(tmp_path / "kept.bak")
    code, _ = run(capsys, "decode", tmp_path / "model.sheet.md")
    assert code == 0 and (tmp_path / "model.xlsx").exists()


def test_a_failed_decode_leaves_an_overwritten_target_intact(book, tmp_path, capsys):
    bad = tmp_path / "bad.sheet.md"
    bad.write_text("not a workbook\n", encoding="utf-8")
    target = tmp_path / "t.xlsx"
    target.write_bytes(b"keep")
    code, _ = run(capsys, "decode", bad, "-o", target, "--overwrite")
    assert code == 1 and target.read_bytes() == b"keep"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []     # no stray temp files


def test_encode_never_replaces_its_own_input(book, tmp_path, capsys):
    before = sha(book)
    code, err = run(capsys, "encode", book, "-o", book)
    assert code == 1 and sha(book) == before
    code, err = run(capsys, "encode", book, "-o", tmp_path / "x" / ".." / "model.xlsx")
    assert code == 1 and sha(book) == before


def test_encode_regenerates_its_own_sidecar(book, tmp_path, capsys):
    side = tmp_path / "model.sheet.md"
    side.write_text("stale", encoding="utf-8")
    code, _ = run(capsys, "encode", book)
    assert code == 0 and side.read_text(encoding="utf-8").startswith("---")


def test_write_cells_output_path_alias_of_original_needs_overwrite(book, tmp_path):
    pytest.importorskip("mcp")
    from cellprose import mcp_server
    before = sha(book)
    link = tmp_path / "again.xlsx"
    os.link(book, link)
    with pytest.raises(Exception, match="overwrite"):
        mcp_server.write_cells(str(book), [{"cell": "Sheet!A2", "value": 9}], output_path=str(link))
    assert sha(book) == before


def test_no_hard_link_fallback_still_refuses_existing_output(tmp_path, monkeypatch):
    """On a filesystem without hard links the no-overwrite guarantee must hold (audit F01 portability note)."""
    from cellprose import cli
    out = tmp_path / "x.xlsx"
    out.write_bytes(b"keep")
    monkeypatch.setattr(cli.os, "link", lambda *a, **k: (_ for _ in ()).throw(OSError("no links")))
    with pytest.raises(FileExistsError):
        cli._atomic(out, lambda t: t.write_bytes(b"new"), overwrite=False)
    assert out.read_bytes() == b"keep"
    fresh = tmp_path / "y.xlsx"
    cli._atomic(fresh, lambda t: t.write_bytes(b"new"), overwrite=False)
    assert fresh.read_bytes() == b"new"
    assert not list(tmp_path.glob(".cellprose-*"))


def test_encode_to_explicit_other_workbook_path_replaces_it(tmp_path):
    """Documented behaviour (audit F15): encode protects its inputs, not an unrelated file named with -o."""
    import openpyxl
    from cellprose.cli import main
    src = tmp_path / "a.xlsx"
    openpyxl.Workbook().save(src)
    other = tmp_path / "other.xlsx"
    other.write_bytes(b"unrelated")
    assert main(["encode", str(src), "-o", str(other), "--recalc", "never"]) == 0
    assert other.read_bytes() != b"unrelated"
    assert main(["encode", str(src), "-o", str(src), "--recalc", "never"]) == 1     # an input is never overwritten


def test_encode_o_writes_through_a_symlink_and_keeps_the_link(book, tmp_path):
    target = tmp_path / "real.sheet.md"
    target.write_text("old")
    link = tmp_path / "link.sheet.md"
    link.symlink_to(target)
    assert main(["encode", str(book), "-o", str(link), "--recalc", "never"]) == 0
    assert link.is_symlink() and target.read_text().startswith("---")


def test_encode_o_writes_into_a_named_pipe(book, tmp_path):
    import threading
    fifo = tmp_path / "pipe.sheet.md"
    os.mkfifo(fifo)
    got = []
    t = threading.Thread(target=lambda: got.append(open(fifo).read()))
    t.start()
    assert main(["encode", str(book), "-o", str(fifo), "--recalc", "never"]) == 0
    t.join(10)
    assert stat_is_fifo(fifo) and got and got[0].startswith("---")


def stat_is_fifo(p):
    import stat
    return stat.S_ISFIFO(os.stat(p).st_mode)


def test_encode_o_dev_stdout_works(book, tmp_path):
    import subprocess
    code = ("import sys; from cellprose.cli import main; "
            "sys.exit(main(['encode', sys.argv[1], '-o', '/dev/stdout', '--recalc', 'never']))")
    for sink in (subprocess.PIPE, open(tmp_path / "redirected.txt", "wb")):
        r = subprocess.run([sys.executable, "-c", code, str(book)], stdout=sink, stderr=subprocess.PIPE, timeout=60)
        assert r.returncode == 0, r.stderr
    assert (tmp_path / "redirected.txt").read_text().startswith("---")
