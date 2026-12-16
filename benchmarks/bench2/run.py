"""Run arms on a bench2 split. One call per (arm, model, workbook, repeat) answers all of the workbook's questions, as
the published benchmark does; every token is priced uncached (list price), and the billed amount is kept beside it.

  python3 benchmarks/bench2/run.py --split dev --arms cp_full,cp_ask --models haiku55 --reps 1 --cap 2

Arms
  cp_full    the published one-shot arm: the whole workbook as Cellprose v0.3 text in the prompt
  cp_lean    the published lean agent (Addendum A, E34): the index in the prompt; read_range, find, trace, whatif
  xlsx_pro   the strongest XLSX agent we could build: bash with python3 (openpyxl, pandas, formulas), read_file,
             view_xlsx, and recalc (LibreOffice recalculation that returns cell values), 40 turns
  cp_ask   plan-and-execute (cellprose.engine.plan, the code `cellprose ask` ships): a question-aware slice and an exact engine; one call, or two when a plan fails

Added after the freeze (commit 070e660), before any held-out accuracy was read, so that every architecture the brief
names is measured; none of them was tuned:
  cp_slice     ablation: cp_ask's question-aware slice as one-shot context, no engine (isolates retrieval)
  xlsx_shell   the published `agent_xlsx`: its system prompt, bash and read_file (python3 with openpyxl)
  xlsx_viewer  the published `agent_xlsx_viewer`: as xlsx_shell plus view_xlsx (formulas next to cached values)
All agent arms share the same limits (40 turns, $1 per call).

Results: benchmarks/bench2/results/bench2_<split>/<model>/<arm>/<workbook>.r<k>.json. A run resumes: finished calls are
skipped. Infrastructure failures (credit, rate limit, network) are not recorded, so a resume retries them. `--cap` stops
starting new calls once this invocation's list-price spend reaches it.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import traceback
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve()
DOM = HERE.parents[1]          # benchmarks/
REPO = HERE.parents[2]
sys.path.insert(0, str(DOM))
sys.path.insert(0, str(REPO / "benchmarks"))
sys.path.insert(0, str(REPO / "src"))

from runner import models as M  # noqa: E402
from runner.agent import LEAN_TOOLS, TOOLS, VIEW_XLSX, VIEWER_TOOLS, Sandbox, get_agent, run_agent  # noqa: E402
from runner.cost import billed_cost, call_cost  # noqa: E402
from runner.prompts import AGENT_SYSTEM, LEAN_SYSTEM, SYSTEM as ONESHOT_SYSTEM  # noqa: E402
from runner.providers import get_provider  # noqa: E402
from runner.store import infrastructure, recordable  # noqa: E402
from runner.types import CallError, Usage  # noqa: E402

from cellprose.engine import plan as P  # noqa: E402
from cellprose.engine.context import focused, full_text  # noqa: E402
from cellprose.engine.model import load  # noqa: E402

ARMS = ("cp_full", "cp_lean", "xlsx_pro", "cp_ask")
EXTRA_ARMS = ("cp_slice", "xlsx_shell", "xlsx_viewer")     # added after the freeze; see the module docstring

RULES = P.RULES
RECALC = {"name": "recalc",
          "description": "Recalculate ./book.xlsx with LibreOffice after setting input cells to new values, and return "
                         "the new values of the cells you list (the file itself is not changed). Example: "
                         "{\"set\": {\"Inputs!B5\": 0.09}, \"read\": [\"DCF!C12\"]}.",
          "parameters": {"type": "object", "properties": {
              "set": {"type": "object", "description": "cell -> new value"},
              "read": {"type": "array", "items": {"type": "string"}}}, "required": ["set", "read"]}}
PRO_TOOLS = TOOLS + [VIEW_XLSX, RECALC]
PRO_SYSTEM = (
    "You answer questions about a spreadsheet workbook stored as ./book.xlsx in the current folder. Tools: bash "
    "(python3 with openpyxl, pandas and the formulas package; LibreOffice as soffice), read_file, view_xlsx (sheets and "
    "used ranges, or the cells of a range with formulas and cached values), and recalc (set inputs, recalculate, read "
    "cells). Work efficiently: look at the structure first, then compute what you need with Python in as few calls as "
    "you can, batching several questions into one script. openpyxl.load_workbook(p) gives formulas and "
    "load_workbook(p, data_only=True) gives cached values; pandas.read_excel reads tables. Trace formula dependencies "
    "by parsing formulas; use recalc for what-if questions. Check your answers against the workbook before you reply. "
    "When done, reply with a single JSON object and nothing else.")


def questions(split_dir: Path, name: str) -> list[dict]:
    return json.loads((split_dir / "questions" / f"{name}.json").read_text())


def qlines(qs) -> str:
    return "\n".join(f"{q['id']} ({q['kind']}): {q['q']}" for q in qs)


def tail(qs) -> str:
    return f"{RULES}\n\nQuestions:\n{qlines(qs)}\n\nReturn JSON like {{\"q1\": ..., \"q2\": ...}} with every question id."


class ProSandbox(Sandbox):
    def call(self, name, args):
        if name == "recalc":
            try:
                m = load(self.dir / "book.xlsx")
                from cellprose.engine import execute
                out = execute.whatif(m, args.get("set") or {}, list(args.get("read") or []))
                return json.dumps(dict(zip(args.get("read") or [], out)), default=str)
            except Exception as e:      # noqa: BLE001
                return f"error: {type(e).__name__}: {e}"
        return super().call(name, args)


def usage_dict(u: Usage) -> dict:
    return {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens, "reasoning_tokens": u.reasoning_tokens,
            "cache_read_tokens": u.cache_read_tokens, "cache_write_tokens": u.cache_write_tokens}


def cached_complete(cfg, provider, system: str, prefix: str, rest: str):
    """A one-shot call whose first user block (the workbook) is marked for caching, so the next question about the
    same workbook within 5 minutes reads it from the cache. OpenAI caches long prefixes automatically."""
    if cfg.provider != "anthropic":
        return provider.complete(cfg, system, prefix + rest)
    from runner.providers import AnthropicProvider
    kw = AnthropicProvider.request(cfg, system, "")
    kw["messages"] = [{"role": "user", "content": [{"type": "text", "text": prefix, "cache_control": {"type": "ephemeral"}},
                                                   {"type": "text", "text": rest}]}]
    with provider.client.messages.stream(**kw) as stream:
        msg = stream.get_final_message()
    res = AnthropicProvider.to_result(msg)
    if msg.stop_reason == "max_tokens":
        from runner.types import Truncated
        raise Truncated(f"hit max_tokens={cfg.max_tokens}", res)
    return res


def run_call(arm: str, cfg, provider, split_dir: Path, name: str, only: list[str] | None = None,
             cached: bool = False) -> dict:
    """One call. Returns the record (answers, usage, costs, timing); raises only for infrastructure failures.
    `only`: answer just these question ids (single-question mode). `cached`: cp_full marks the workbook for caching."""
    path = split_dir / "workbooks" / f"{name}.xlsx"
    qs = questions(split_dir, name)
    if only:
        qs = [q for q in qs if q["id"] in only]
    rec = {"arm": arm, "model": cfg.alias, "model_id": cfg.model_id, "workbook": name, "failed": None}
    if only:
        rec["qid"] = only[0] if len(only) == 1 else only
    t0 = time.perf_counter()
    try:
        if arm == "cp_full":
            text = full_text(path)
            prefix = f'<workbook format="Cellprose">\n{text}\n</workbook>\n\n'
            res = (cached_complete(cfg, provider, ONESHOT_SYSTEM, prefix, tail(qs)) if cached
                   else provider.complete(cfg, ONESHOT_SYSTEM, prefix + tail(qs)))
            rec.update(text=res.text, answers=P.parse(res.text), usage=usage_dict(res.usage),
                       cost_usd=call_cost(cfg, res.usage), billed_usd=billed_cost(cfg, res.usage), turns=1, calls=1)
        elif arm == "cp_slice":
            m = load(path)
            t1 = time.perf_counter()
            sl = focused(path, m, [q["q"] for q in qs], budget=6000)
            slice_seconds = time.perf_counter() - t1
            prefix = f'<workbook format="Cellprose">\n{sl.text}\n</workbook>\n\n'
            res = provider.complete(cfg, ONESHOT_SYSTEM, prefix + tail(qs))
            rec.update(text=res.text, answers=P.parse(res.text), usage=usage_dict(res.usage),
                       cost_usd=call_cost(cfg, res.usage), billed_usd=billed_cost(cfg, res.usage), turns=1, calls=1,
                       slice_tokens=sl.tokens, slice_seconds=slice_seconds, slice_ranges=sl.ranges[:40])
        elif arm in ("cp_lean", "xlsx_pro", "xlsx_shell", "xlsx_viewer"):
            if arm == "cp_lean":
                from cellprose import tools
                user = f"The workbook's index:\n{tools.index(path)}\n\n" + tail(qs)
                system, tl, sb = LEAN_SYSTEM, LEAN_TOOLS, Sandbox({"book.xlsx": path}, lean=True)
            elif arm == "xlsx_pro":
                user = "The workbook is ./book.xlsx.\n\n" + tail(qs)
                system, tl, sb = PRO_SYSTEM, PRO_TOOLS, ProSandbox({"book.xlsx": path})
            else:
                user = "The workbook is ./book.xlsx.\n\n" + tail(qs)
                system = AGENT_SYSTEM
                tl = TOOLS if arm == "xlsx_shell" else VIEWER_TOOLS
                sb = Sandbox({"book.xlsx": path})
            with sb:
                backend = get_agent(cfg, provider, cache=True)
                run = run_agent(cfg, backend, system, user, sb, max_turns=40, max_call_usd=1.0, tools=tl)
            r = run.result
            rec.update(text=r.text, answers=P.parse(r.text), usage=usage_dict(r.usage), cost_usd=r.cost,
                       billed_usd=r.raw_usage.get("billed_usd"), turns=len(run.turns), calls=len(run.turns),
                       tool_calls=len(run.trace), trace=run.trace[:80])
        elif arm == "cp_ask":
            m = load(path)
            out = P.solve(lambda system, prompt: provider.complete(cfg, system, prompt), path, m, qs)
            u = Usage()
            for c in out["calls"]:
                u = Usage(u.input_tokens + c.usage.input_tokens, u.output_tokens + c.usage.output_tokens,
                          (u.reasoning_tokens or 0) + (c.usage.reasoning_tokens or 0),
                          u.cache_read_tokens + c.usage.cache_read_tokens, u.cache_write_tokens + c.usage.cache_write_tokens)
            rec.update(text=out["calls"][-1].text, answers=out["answers"], usage=usage_dict(u),
                       cost_usd=sum(call_cost(cfg, c.usage) for c in out["calls"]),
                       billed_usd=sum(billed_cost(cfg, c.usage) for c in out["calls"]), turns=out["rounds"],
                       calls=len(out["calls"]), trace=out["trace"], slice_tokens=out["slice_tokens"],
                       slice_seconds=out["slice_seconds"], model_load_seconds=m.build_seconds)
        else:
            raise ValueError(arm)
    except CallError as e:
        if infrastructure(e):
            raise
        r = e.result
        u = r.usage if r is not None else Usage()
        cost = r.cost if (r is not None and r.cost is not None) else call_cost(cfg, u)
        rec.update(failed=e.kind, error=str(e)[:300], text=(r.text if r is not None else ""), answers={},
                   usage=usage_dict(u), cost_usd=cost,
                   billed_usd=(r.raw_usage or {}).get("billed_usd", billed_cost(cfg, u)) if r is not None else 0.0)
    except Exception as e:      # noqa: BLE001 - an API rejection (e.g. prompt too long) is the call's own failure
        if not recordable(e) or infrastructure(e):
            raise
        rec.update(failed="api_error", error=f"{type(e).__name__}: {str(e)[:300]}", text="", answers={},
                   usage=usage_dict(Usage()), cost_usd=0.0, billed_usd=0.0)
    rec["wall_seconds"] = time.perf_counter() - t0
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--models", default="haiku55")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--workbooks", default="")
    ap.add_argument("--cap", type=float, required=True, help="stop starting calls after this much list-price spend (USD)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default="")
    ap.add_argument("--mode", choices=["batch", "single"], default="batch",
                    help="single: one call per question, the questions of a workbook in order (cp_full caches the "
                         "workbook text across them)")
    a = ap.parse_args()
    split_dir = Path(a.split) if "/" in a.split else HERE.parent / a.split
    out_root = Path(a.out) if a.out else DOM / "results" / (f"bench2_{split_dir.name}" +
                                                            ("_single" if a.mode == "single" else ""))
    names = sorted(p.stem for p in (split_dir / "questions").glob("*.json"))
    if a.workbooks:
        names = [n for n in names if any(w in n for w in a.workbooks.split(","))]
    jobs = []
    for rep in range(1, a.reps + 1):
        for alias in a.models.split(","):
            for arm in a.arms.split(","):
                for n in names:
                    f = out_root / alias / arm / f"{n}.r{rep}.json"
                    if a.mode == "single":
                        if not (out_root / alias / arm / f"{n}.done.r{rep}").exists():
                            jobs.append((rep, alias, arm, n, f))
                    elif not f.exists():
                        jobs.append((rep, alias, arm, n, f))
    print(f"{len(jobs)} calls to make; cap ${a.cap:.2f}", flush=True)
    providers, lock = {}, threading.Lock()
    spent = [0.0]
    stop = [False]

    def work(job):
        rep, alias, arm, n, f = job
        with lock:
            if stop[0] or spent[0] >= a.cap:
                return f"skipped (cap) {alias}/{arm}/{n}"
            cfg = M.get(alias)
            if alias not in providers:
                providers[alias] = get_provider(cfg)
        if a.mode == "single":
            return single(job, cfg)
        try:
            rec = run_call(arm, cfg, providers[alias], split_dir, n)
        except Exception as e:      # noqa: BLE001
            if recordable(e) and infrastructure(e):
                with lock:
                    stop[0] = True
                return f"INFRA {alias}/{arm}/{n}: {type(e).__name__}: {str(e)[:200]} (stopping; resume later)"
            return f"BUG {alias}/{arm}/{n}: {type(e).__name__}: {e}\n{traceback.format_exc()[-800:]}"
        rec["rep"] = rep
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rec, indent=1, default=str))
        with lock:
            spent[0] += rec.get("cost_usd") or 0.0
            s = spent[0]
        return (f"{alias}/{arm}/{n} r{rep}: ${rec.get('cost_usd', 0):.4f} {rec.get('wall_seconds', 0):.0f}s "
                f"turns={rec.get('turns')} failed={rec.get('failed')} (run total ${s:.3f})")

    def single(job, cfg):
        rep, alias, arm, n, f = job
        msgs = []
        for q in questions(split_dir, n):
            g = f.with_name(f"{n}.{q['id']}.r{rep}.json")
            if g.exists():
                continue
            with lock:
                if stop[0] or spent[0] >= a.cap:
                    return f"skipped (cap) {alias}/{arm}/{n}"
            try:
                rec = run_call(arm, cfg, providers[alias], split_dir, n, only=[q["id"]], cached=(arm == "cp_full"))
            except Exception as e:      # noqa: BLE001
                if recordable(e) and infrastructure(e):
                    with lock:
                        stop[0] = True
                    return f"INFRA {alias}/{arm}/{n}: {type(e).__name__}: {str(e)[:200]}"
                return f"BUG {alias}/{arm}/{n}/{q['id']}: {type(e).__name__}: {e}\n{traceback.format_exc()[-800:]}"
            rec["rep"] = rep
            g.parent.mkdir(parents=True, exist_ok=True)
            g.write_text(json.dumps(rec, indent=1, default=str))
            with lock:
                spent[0] += rec.get("cost_usd") or 0.0
            msgs.append(f"{q['id']}:${rec.get('cost_usd', 0):.4f}")
        f.with_name(f"{n}.done.r{rep}").write_text("")
        return f"{alias}/{arm}/{n} r{rep} single: " + " ".join(msgs) + f" (run total ${spent[0]:.3f})"

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for fut in as_completed([ex.submit(work, j) for j in jobs]):
            print(fut.result(), flush=True)
    print(f"done; list-price spend this invocation ${spent[0]:.4f}", flush=True)


if __name__ == "__main__":
    main()
