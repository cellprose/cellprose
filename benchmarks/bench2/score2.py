"""Score bench2 results and compare arms.

Accuracy is exact match per question (a list must equal the truth set; a value must be within the published scorer's
tolerance: 0.5% relative for non-integers, 0.01 for integers; strings case-insensitive). F1 partial credit for lists is
reported beside it, not instead of it. Cost per correct answer = total list-price cost / number of exactly correct
answers; arms are compared with the published paired bootstrap over workbooks (benchmarks/stats.py), on uncached and on
billed cost.

  python3 benchmarks/bench2/score2.py --split dev [--baseline xlsx_pro]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve()
DOM = HERE.parents[1]
sys.path.insert(0, str(DOM))

from score import cells, num  # noqa: E402

ORDER = ["simple", "formula", "financial", "multistep", "large"]


def score_q(q, ans) -> tuple[float, float]:
    """(exact, f1)."""
    sheet = q["cell"].rsplit("!", 1)[0]
    t = q["truth"]
    if q["kind"] == "value":
        tn, an = num(t), num(ans)
        if tn is not None:
            tol = 0.01 if float(tn).is_integer() else max(abs(tn) * 0.005, 0.01 if abs(tn) >= 2 else abs(tn) * 0.005)
            ok = an is not None and abs(an - tn) <= tol
        else:
            ok = isinstance(ans, str) and ans.strip().lower() == str(t).strip().lower()
        return float(ok), float(ok)
    if q["kind"] == "address":
        ok = bool(cells(ans, sheet)) and cells(ans, sheet) == cells(t, sheet)
        return float(ok), float(ok)
    truth = cells(t, sheet)
    got = cells(ans, sheet) if isinstance(ans, (list, str)) else set()
    if not truth and not got:
        given = isinstance(ans, (list, str))
        return float(given), float(given)
    tp = len(truth & got)
    p = tp / len(got) if got else 0.0
    r = tp / len(truth) if truth else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return float(truth == got), f1


def load_rows(split_dir: Path, res_dir: Path):
    qcache = {}
    calls, qrows = [], []
    for f in sorted(res_dir.glob("*/*/*.json")):
        rec = json.loads(f.read_text())
        wb = rec["workbook"]
        if wb not in qcache:
            qcache[wb] = json.loads((split_dir / "questions" / f"{wb}.json").read_text())
        qs = qcache[wb]
        if rec.get("qid"):                       # single-question mode: one record per question
            qs = [q for q in qs if q["id"] == rec["qid"]]
        ex = f1s = 0.0
        for q in qs:
            e, f1 = score_q(q, (rec.get("answers") or {}).get(q["id"]))
            ex += e
            f1s += f1
            qrows.append({"model": rec["model"], "arm": rec["arm"], "workbook": wb, "rep": rec.get("rep", 1),
                          "qid": q["id"], "type": q["type"], "category": q["category"],
                          "xlsx_favored": q.get("xlsx_favored", False), "exact": e, "f1": f1})
        calls.append({"model": rec["model"], "encoding": rec["arm"], "workbook": wb, "rep": rec.get("rep", 1),
                      "cost": rec.get("cost_usd") or 0.0, "billed": rec.get("billed_usd") or 0.0,
                      "acc": ex / len(qs), "f1": f1s / len(qs), "n": len(qs), "correct": ex,
                      "wall": rec.get("wall_seconds") or 0.0, "turns": rec.get("turns") or 0,
                      "failed": rec.get("failed"), "input_tokens": (rec.get("usage") or {}).get("input_tokens", 0)
                      + (rec.get("usage") or {}).get("cache_read_tokens", 0)
                      + (rec.get("usage") or {}).get("cache_write_tokens", 0),
                      "output_tokens": (rec.get("usage") or {}).get("output_tokens", 0)})
    return calls, qrows


def summary(calls, qrows) -> str:
    out = ["| Model | Arm | Calls | Exact acc. | F1 | Cost per call (list) | Billed per call | Cost per correct (list) | "
           "Billed per correct | Mean wall s | Mean turns | Mean input tokens | Failed |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    g = defaultdict(list)
    for c in calls:
        g[(c["model"], c["encoding"])].append(c)
    for (mo, arm), cs in sorted(g.items()):
        n = len(cs)
        corr = sum(c["correct"] for c in cs)
        nq = sum(c["n"] for c in cs)
        cost, billed = sum(c["cost"] for c in cs), sum(c["billed"] for c in cs)
        out.append(f"| {mo} | {arm} | {n} | {100 * corr / nq:.1f}% | {100 * sum(c['f1'] * c['n'] for c in cs) / nq:.1f}% | "
                   f"${cost / n:.4f} | ${billed / n:.4f} | ${cost / corr if corr else float('inf'):.5f} | "
                   f"${billed / corr if corr else float('inf'):.5f} | {sum(c['wall'] for c in cs) / n:.0f} | "
                   f"{sum(c['turns'] for c in cs) / n:.1f} | {sum(c['input_tokens'] for c in cs) / n:,.0f} | "
                   f"{sum(1 for c in cs if c['failed'])} |")
    out += ["", "Exact accuracy by category (questions):", "",
            "| Model | Arm | " + " | ".join(ORDER) + " | xlsx-favored |", "|---|---|" + "---|" * (len(ORDER) + 1)]
    g2 = defaultdict(list)
    for r in qrows:
        g2[(r["model"], r["arm"], r["category"])].append(r["exact"])
        if r["xlsx_favored"]:
            g2[(r["model"], r["arm"], "xf")].append(r["exact"])
    for mo, arm in sorted({(r["model"], r["arm"]) for r in qrows}):
        cellsx = []
        for cat in ORDER + ["xf"]:
            v = g2.get((mo, arm, cat))
            cellsx.append(f"{100 * sum(v) / len(v):.0f}% ({len(v)})" if v else "-")
        out.append(f"| {mo} | {arm} | " + " | ".join(cellsx) + " |")
    return "\n".join(out)


def compare(calls, arm, baselines, cost_key="cost") -> str:
    import pandas as pd
    from stats import paired_comparison
    df = pd.DataFrame(calls)
    df["cost"] = df[cost_key]
    lines = [f"| Model | {arm} vs | Workbooks | Accuracy (arm / baseline) | Cost per correct ratio [95% CI] | Verdict |",
             "|---|---|---|---|---|---|"]
    for mo in sorted(df.model.unique()):
        for b in baselines:
            r = paired_comparison(df, mo, arm, b)
            if r is None:
                continue
            lines.append(f"| {mo} | {b} | {r['n_workbooks']} | {100 * r['acc']:.1f}% / {100 * r['acc_baseline']:.1f}% | "
                         f"{r['ratio']:.2f} [{r['ratio_lo']:.2f}, {r['ratio_hi']:.2f}] | {r['verdict']} |")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--results", default="")
    ap.add_argument("--arm", default="cp_ask")
    ap.add_argument("--baselines", default="xlsx_pro,cp_lean,cp_full")
    a = ap.parse_args()
    split_dir = Path(a.split) if "/" in a.split else HERE.parent / a.split
    res_dir = Path(a.results) if a.results else DOM / "results" / f"bench2_{split_dir.name}"
    calls, qrows = load_rows(split_dir, res_dir)
    text = summary(calls, qrows)
    arms = {c["encoding"] for c in calls}
    if a.arm in arms:
        bl = [b for b in a.baselines.split(",") if b in arms and b != a.arm]
        text += "\n\nPaired bootstrap over workbooks, list price (every token uncached):\n\n" + compare(calls, a.arm, bl)
        text += "\n\nThe same, billed (provider caching as it happened):\n\n" + compare(calls, a.arm, bl, "billed")
    print(text)
    (res_dir / "summary.md").write_text(text + "\n")
    (res_dir / "questions.json").write_text(json.dumps(qrows))
