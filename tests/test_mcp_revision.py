"""Revision pinning (audit F08): the slice text, the token and every operation of a pinned plan describe one revision."""
from __future__ import annotations

import json
import shutil

import openpyxl
import pytest

pytest.importorskip("mcp")
from cellprose import mcp_server as srv  # noqa: E402
from cellprose.engine import context  # noqa: E402


def _book(path, price):
    wb = openpyxl.Workbook()
    wb.active.append(["Price", price])
    wb.active["C1"] = "=B1*2"
    wb.save(path)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CELLPROSE_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("CELLPROSE_ROOT", raising=False)
    monkeypatch.delenv("SHEETMARK_ROOT", raising=False)
    live, other = tmp_path / "live.xlsx", tmp_path / "other.xlsx"
    _book(live, 11)
    _book(other, 22)
    return live, other


def _slice(p, **kw):
    return srv.workbook_slice(str(p), ["Price?"], with_revision=True, **kw)


def test_slice_text_and_token_come_from_the_same_bytes_even_if_the_file_is_replaced_mid_read(env, monkeypatch):
    live, other = env
    real = context.focused
    def swapping(path, m, qs, **kw):
        shutil.copy(other, live)                      # the live file changes while the slice is built
        return real(path, m, qs, **kw)
    monkeypatch.setattr(context, "focused", swapping)
    text = _slice(live)
    monkeypatch.undo()
    token, body = text.split("\n", 1)[0].split()[1], text.split("\n", 1)[1]
    assert "11" in body and "22" not in body              # evidence of the original
    plan = {"q1": {"op": "value", "cell": "Sheet!B1"}}
    with pytest.raises(Exception, match="changed since the slice"):
        srv.run_plan(str(live), plan, revision=token)     # the live file is now the other revision


def test_pinned_plan_matches_and_reports_the_token(env):
    live, _ = env
    token = _slice(live).split("\n", 1)[0].split()[1]
    out = json.loads(srv.run_plan(str(live), {"q1": {"op": "value", "cell": "Sheet!B1"}}, revision=token))
    assert out == {"_revision": token, "q1": 11}


@pytest.mark.parametrize("bad", ["", " ", "a", "abc123", "0" * 11, "0" * 13, "zzzzzzzzzzzz"])
def test_blank_short_or_malformed_tokens_are_refused(env, bad):
    live, _ = env
    with pytest.raises(Exception, match="revision"):
        srv.run_plan(str(live), {"q1": {"op": "value", "cell": "Sheet!B1"}}, revision=bad)


def test_valid_token_with_added_whitespace_is_refused(env):
    live, _ = env
    token = _slice(live).splitlines()[0].split()[-1]
    with pytest.raises(Exception, match="revision"):
        srv.run_plan(str(live), {"q1": {"op": "value", "cell": "Sheet!B1"}}, revision=" " + token)


def test_a_caller_operation_cannot_overwrite_response_metadata(env):
    live, _ = env
    token = _slice(live).split("\n", 1)[0].split()[1]
    with pytest.raises(Exception, match="reserved"):
        srv.run_plan(str(live), {"_revision": {"op": "value", "cell": "Sheet!B1"}}, revision=token)


def test_unpinned_legacy_call_keeps_its_shape(env):
    live, _ = env
    out = json.loads(srv.run_plan(str(live), {"q1": {"op": "value", "cell": "Sheet!B1"}, "_note": {"op": "value", "cell": "Sheet!C1"}}))
    assert set(out) == {"q1", "_note"} and out["q1"] == 11            # no _revision key, underscore ids still allowed
    assert srv.workbook_slice(str(live), ["Price?"]).startswith("#") or "revision:" not in srv.workbook_slice(str(live), ["Price?"])


def test_pinned_whatif_reads_the_pinned_bytes_not_a_replacement(env, monkeypatch):
    live, other = env
    token = _slice(live).split("\n", 1)[0].split()[1]
    from cellprose.engine import engine as eng
    from cellprose.engine import execute
    seen = []
    def fake(path, edits, timeout=120):
        seen.append(openpyxl.load_workbook(path).active["B1"].value)
        return {"Sheet!C1": 0}
    real_run, calls = execute.run, []
    def swapping_run(m, op, used=None):
        if not calls:
            shutil.copy(other, live)                                   # replacement lands during the plan
        calls.append(op)
        return real_run(m, op, used)
    monkeypatch.setattr(eng, "_recalc_with", fake)
    monkeypatch.setattr(execute, "run", swapping_run)
    plan = {"a": {"op": "value", "cell": "Sheet!B1"}, "b": {"op": "whatif", "set": {"Sheet!B1": 5}, "read": "Sheet!C1"}}
    out = json.loads(srv.run_plan(str(live), plan, revision=token))
    assert seen == [11] and out["a"] == 11                             # the what-if recalculated revision 11, not 22
