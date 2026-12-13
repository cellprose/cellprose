"""Question generators for bench2. Every truth is computed from the recalculated workbook (cached values, the formula
graph, or a LibreOffice recalculation after an edit), never written by hand.

A question is a dict: id, type, kind (value | address | list), category (simple | formula | financial | large |
multistep), q (the text a model sees), cell (a cell on the sheet the question is about; the scorer's default sheet),
truth, and xlsx_favored (true where a shell agent with Python should have the edge: counting and statistics over
thousands of rows).

Wording comes from one of two pools: `dev` (public, used while building the arms) and `heldout` (worded differently,
used only for the frozen held-out run), so an arm cannot be tuned to the held-out phrasing.
"""
from __future__ import annotations

import statistics
from collections import defaultdict

from openpyxl.utils import get_column_letter as L

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December"]

T = {   # type -> (dev wordings, held-out wordings)
    "op_seg_rev": (["What is the projected revenue of the {seg} segment in {year}?",
                    "How much revenue does the {seg} segment bring in for {year}?"],
                   ["In {year}, what revenue is forecast for {seg}?",
                    "Give the {year} revenue figure for the {seg} business."]),
    "op_line": (["What is {line} in {year}?", "What is the {year} value of {line}?"],
                ["What does the model show for {line} in {year}?", "Report {line} for the year {year}."]),
    "op_addr": (["Which cell holds {line} for {year}? Give its cell address.",
                 "Which cell contains the {year} {line} figure? Give its cell address."],
                ["Where in the workbook is {year} {line} calculated? Give the cell address.",
                 "Point to the cell with {line} for {year} (cell address)."]),
    "op_inputs": (["Which typed-in cells on the Assumptions sheet does free cash flow for {year} depend on, directly or "
                   "indirectly?"],
                  ["List every Assumptions input that feeds, directly or through other formulas, the {year} free cash "
                   "flow."]),
    "op_whatif_ev": (["If the discount rate were {new} instead of {old}, what would the enterprise value be?"],
                     ["Suppose the discount rate moves from {old} to {new}. What enterprise value results?"]),
    "op_whatif_ni": (["If the annual growth of the {seg} segment were {new} instead of {old}, what would net income be "
                      "in {year}?"],
                     ["Assume {seg} grows at {new} a year rather than {old}. What is {year} net income then?"]),
    "op_override": (["In the Revenue sheet, which cells hold typed-in numbers where the rest of the row uses formulas?"],
                    ["Are any projected revenue figures on the Revenue sheet typed in by hand instead of calculated? "
                     "List those cells."]),
    "op_inconsistent": (["On the P&L sheet, which formulas in the years after the first do not follow the pattern of the "
                         "other formulas in their row?"],
                        ["Some P&L formulas (first year aside) are calculated differently from the rest of their row. "
                         "Which cells are they?"]),
    "op_literal": (["Which formula on the P&L sheet uses a hard-coded percentage instead of referring to the "
                    "Assumptions sheet?"],
                   ["Find the P&L cell whose formula embeds a constant rate rather than linking to an assumption."]),
    "op_cagr": (["What is the compound annual growth rate of total revenue from {y1} to {y2}? Give it as a decimal "
                 "(0.05 for 5%)."],
                ["Between {y1} and {y2}, at what compound annual rate does total revenue grow? Answer as a decimal "
                 "(0.05 means 5%)."]),
    "op_best_growth": (["Which segment's revenue grows the most in percentage terms from {y1} to {y2}?"],
                       ["From {y1} to {y2}, which segment has the highest percentage revenue growth?"]),
    "op_avg_margin": (["What is the average EBITDA margin over {y1} to {y2} (inclusive)? Give it as a decimal."],
                      ["Averaged across the years {y1}-{y2}, what is the EBITDA margin? Answer as a decimal."]),
    "lg_amount": (["What is the amount of invoice {inv}?", "What was invoice {inv} billed for in total?"],
                  ["How much was invoice {inv} for?", "Give the total amount on invoice {inv}."]),
    "lg_customer": (["Which customer ID placed invoice {inv}?"], ["Invoice {inv} was billed to which customer ID?"]),
    "lg_addr": (["Which cell holds the unit price of invoice {inv}? Give its cell address."],
                ["Where is the unit price for invoice {inv} stored? Give the cell address."]),
    "lg_region_month": (["What were total sales in the {region} region in {month}?"],
                        ["How much did the {region} region sell in {month} in total?"]),
    "lg_cust_total": (["What is the total amount of the invoices with status Paid for customer {cust}?"],
                      ["Add up the amounts of {cust}'s invoices that are marked Paid. What is the total?"]),
    "lg_count": (["How many {prod} invoices have the status Overdue?"],
                 ["Count the invoices for {prod} that are overdue."]),
    "lg_median": (["What is the median quantity per invoice in the {region} region?"],
                  ["Across invoices from the {region} region, what is the median quantity?"]),
    "lg_top_product": (["Which product had the highest total invoice amount in {month}?"],
                       ["In {month}, which product brought in the most money?"]),
    "bd_lookup": (["What was the actual spend of {dept} in {month}?"], ["How much did {dept} actually spend in {month}?"]),
    "bd_pct": (["What was {dept}'s variance in {month} as a share of its budget? Give it as a decimal."],
               ["Relative to budget, how far off was {dept} in {month}? Answer as a decimal share of budget."]),
    "bd_over_q": (["Which department overspent its budget by the largest amount in Q{q} ({m1} to {m3})?"],
                  ["In the quarter {m1}-{m3}, which department was furthest over budget in absolute terms?"]),
    "bd_total_var_q": (["By how much did total actual spend exceed total budget across all departments in Q{q} "
                        "({m1} to {m3})? Give a negative number if spend was under budget."],
                       ["For {m1} through {m3}, what is total actual spend minus total budget over all departments? "
                        "Negative if under budget."]),
    "bd_months_over": (["In how many months did {dept} spend more than its budget?"],
                       ["Count the months in which {dept}'s actual spend was above budget."]),
    "rw_inputs": (["Which typed-in numbers does {target} depend on, directly or through other formulas? List their cells."],
                  ["Trace {target} back to its inputs: list every cell holding a typed-in number that it depends on, "
                   "directly or indirectly."]),
    "rw_whatif": (["If {inp} were {new} instead of {old}, what would {out} be?"],
                  ["Suppose {inp} is changed from {old} to {new}. What value does {out} take?"]),
}
KIND = {"op_seg_rev": "value", "op_line": "value", "op_addr": "address", "op_inputs": "list", "op_whatif_ev": "value",
        "op_whatif_ni": "value", "op_override": "list", "op_inconsistent": "list", "op_literal": "list",
        "op_cagr": "value", "op_best_growth": "value", "op_avg_margin": "value", "lg_amount": "value",
        "lg_customer": "value", "lg_addr": "address", "lg_region_month": "value", "lg_cust_total": "value",
        "lg_count": "value", "lg_median": "value", "lg_top_product": "value", "bd_lookup": "value", "bd_pct": "value",
        "bd_over_q": "value", "bd_total_var_q": "value", "bd_months_over": "value", "rw_inputs": "list",
        "rw_whatif": "value"}
CATEGORY = {"op_seg_rev": "simple", "op_line": "simple", "op_addr": "simple", "op_inputs": "formula",
            "op_whatif_ev": "financial", "op_whatif_ni": "financial", "op_override": "financial",
            "op_inconsistent": "financial", "op_literal": "financial", "op_cagr": "multistep",
            "op_best_growth": "multistep", "op_avg_margin": "multistep", "lg_amount": "large", "lg_customer": "large",
            "lg_addr": "large", "lg_region_month": "large", "lg_cust_total": "large", "lg_count": "large",
            "lg_median": "large", "lg_top_product": "large", "bd_lookup": "simple", "bd_pct": "simple",
            "bd_over_q": "multistep", "bd_total_var_q": "multistep", "bd_months_over": "multistep",
            "rw_inputs": "formula", "rw_whatif": "formula"}
XLSX_FAVORED = {"lg_cust_total", "lg_count", "lg_median", "lg_top_product"}


def _q(rng, split, typ, cell, truth, **kw):
    text = rng.choice(T[typ][0 if split == "dev" else 1]).format(**kw)
    return {"type": typ, "kind": KIND[typ], "category": CATEGORY[typ], "q": text, "cell": cell, "truth": truth,
            "xlsx_favored": typ in XLSX_FAVORED}


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _rate(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") if x else "0"


# ------------------------------------------------------------------------------------------------ operating model
def opmodel_questions(rng, split, m, meta, path, recalc) -> list[dict]:
    years, col, segs = meta["years"], meta["col"], meta["segments"]
    pl, cf = meta["pl"], meta["cf"]
    V = m.values
    out = []
    s = rng.choice(segs)
    y = rng.choice(years[1:])
    a = f"Revenue!{col[y]}{meta['seg_row'][s]}"
    out.append(_q(rng, split, "op_seg_rev", a, V[a], seg=s, year=y))
    line, sheet, row = rng.choice([("EBITDA", "P&L", pl["EBITDA"]), ("net income", "P&L", pl["Net income"]),
                                   ("gross profit", "P&L", pl["Gross profit"]),
                                   ("free cash flow", "Cash Flow", cf["Free cash flow"])])
    y = rng.choice(years)
    a = f"{sheet}!{col[y]}{row}"
    out.append(_q(rng, split, "op_line", a, V[a], line=line, year=y))
    line2, sheet2, row2 = rng.choice([("EBIT", "P&L", pl["EBIT"]), ("tax", "P&L", pl["Tax"]),
                                      ("capex", "Cash Flow", cf["Capex"]), ("D&A", "P&L", pl["D&A"])])
    y = rng.choice(years)
    a = f"{sheet2}!{col[y]}{row2}"
    out.append(_q(rng, split, "op_addr", a, a, line=line2, year=y))
    y = rng.choice(years[1:])
    a = f"Cash Flow!{col[y]}{cf['Free cash flow']}"
    ins = sorted(p for p in m.transitive_precedents(a) if p.startswith("Assumptions!") and m.is_typed_number(p))
    out.append(_q(rng, split, "op_inputs", a, ins, year=y))
    # what-if: discount rate -> enterprise value
    dr_cell = "Assumptions!" + meta["scal"]["dr"][0]
    old = V[dr_cell]
    new = round(old + rng.choice([-0.02, -0.01, 0.01, 0.02]), 3)
    after = recalc({dr_cell: new})
    out.append(_q(rng, split, "op_whatif_ev", "DCF!C12", after["DCF!C12"], old=_rate(old), new=_rate(new)))
    # what-if: a segment's growth -> last-year net income
    s = rng.choice(segs)
    g_cell = f"Assumptions!C{meta['seg_row'][s]}"
    old = V[g_cell]
    new = round(old + rng.choice([-0.03, -0.02, 0.02, 0.03]), 3)
    after = recalc({g_cell: new})
    ni = f"P&L!{col[years[-1]]}{pl['Net income']}"
    out.append(_q(rng, split, "op_whatif_ni", ni, after[ni], seg=s, old=_rate(old), new=_rate(new), year=years[-1]))
    an = meta["anomalies"]
    out.append(_q(rng, split, "op_override", an["override"][0], an["override"]))
    # every P&L formula after the first year whose pattern differs from most of its row (the planted pattern break,
    # and the planted hidden literal, which also breaks its row)
    breaks = []
    for name, row in pl.items():
        cells = [f"P&L!{col[yy]}{row}" for yy in years[1:]]
        pats = [m.r1c1(c) for c in cells]
        if any(p is None for p in pats):
            continue
        top = max(set(pats), key=pats.count)
        breaks += [c for c, p in zip(cells, pats) if p != top]
    out.append(_q(rng, split, "op_inconsistent", an["inconsistent"][0], sorted(breaks)))
    out.append(_q(rng, split, "op_literal", an["literal"][0], an["literal"]))
    tot = meta["rev_total_row"]
    y1, y2 = sorted(rng.sample(years, 2))
    r1, r2 = V[f"Revenue!{col[y1]}{tot}"], V[f"Revenue!{col[y2]}{tot}"]
    out.append(_q(rng, split, "op_cagr", f"Revenue!{col[y2]}{tot}", (r2 / r1) ** (1 / (y2 - y1)) - 1, y1=y1, y2=y2))
    for _ in range(10):
        y1, y2 = sorted(rng.sample(years, 2))
        g = {sg: V[f"Revenue!{col[y2]}{meta['seg_row'][sg]}"] / V[f"Revenue!{col[y1]}{meta['seg_row'][sg]}"]
             for sg in segs}
        top = sorted(g.values(), reverse=True)
        if top[0] - top[1] > 0.01:
            best = max(g, key=g.get)
            out.append(_q(rng, split, "op_best_growth", f"Revenue!{col[y2]}{meta['seg_row'][best]}", best, y1=y1, y2=y2))
            break
    y1, y2 = sorted(rng.sample(years, 2))
    ms = [V[f"P&L!{col[yy]}{pl['EBITDA margin']}"] for yy in years if y1 <= yy <= y2]
    out.append(_q(rng, split, "op_avg_margin", f"P&L!{col[y2]}{pl['EBITDA margin']}", sum(ms) / len(ms), y1=y1, y2=y2))
    return out


# ------------------------------------------------------------------------------------------------ ledger
def ledger_questions(rng, split, m, meta, path, recalc) -> list[dict]:
    V = m.values
    rows = meta["rows"]
    amt = {r["row"]: V[f"Transactions!H{r['row']}"] for r in rows}
    out = []
    r = rng.choice(rows)
    out.append(_q(rng, split, "lg_amount", f"Transactions!H{r['row']}", amt[r["row"]], inv=r["inv"]))
    r = rng.choice(rows)
    out.append(_q(rng, split, "lg_customer", f"Transactions!C{r['row']}", r["cust"], inv=r["inv"]))
    r = rng.choice(rows)
    out.append(_q(rng, split, "lg_addr", f"Transactions!G{r['row']}", f"Transactions!G{r['row']}", inv=r["inv"]))
    reg = rng.choice(list(meta["summary_rows"]))
    mo = rng.randrange(12)
    a = f"Summary!{L(mo + 2)}{meta['summary_rows'][reg]}"
    out.append(_q(rng, split, "lg_region_month", a, V[a], region=reg, month=MONTH_NAMES[mo]))
    by_c = defaultdict(list)
    for x in rows:
        by_c[x["cust"]].append(x)
    cust = rng.choice([c for c, xs in by_c.items() if sum(1 for x in xs if x["status"] == "Paid") >= 3])
    tot = sum(amt[x["row"]] for x in by_c[cust] if x["status"] == "Paid")
    out.append(_q(rng, split, "lg_cust_total", f"Transactions!H{by_c[cust][0]['row']}", tot, cust=cust))
    prod = rng.choice(sorted({x["prod"] for x in rows}))
    cnt = sum(1 for x in rows if x["prod"] == prod and x["status"] == "Overdue")
    out.append(_q(rng, split, "lg_count", "Transactions!I2", cnt, prod=prod))
    reg = rng.choice(sorted({x["region"] for x in rows}))
    med = statistics.median(x["qty"] for x in rows if x["region"] == reg)
    out.append(_q(rng, split, "lg_median", "Transactions!F2", med, region=reg))
    for _ in range(12):
        mo = rng.randrange(12)
        tp = defaultdict(float)
        for x in rows:
            if x["month"] == mo + 1:
                tp[x["prod"]] += amt[x["row"]]
        top = sorted(tp.values(), reverse=True)
        if len(top) > 1 and top[0] - top[1] > 0.02 * top[0]:
            out.append(_q(rng, split, "lg_top_product", "Transactions!E2", max(tp, key=tp.get), month=MONTH_NAMES[mo]))
            break
    return out


# ------------------------------------------------------------------------------------------------ budget vs actual
def budget_questions(rng, split, m, meta, path, recalc) -> list[dict]:
    from .families import MONTHS
    V = m.values
    depts, row = meta["departments"], meta["row"]
    out = []
    d, mo = rng.choice(depts), rng.randrange(12)
    a = f"Actual!{L(mo + 2)}{row[d]}"
    out.append(_q(rng, split, "bd_lookup", a, V[a], dept=d, month=MONTH_NAMES[mo]))
    d, mo = rng.choice(depts), rng.randrange(12)
    a = f"Variance!{L(mo + 2)}{meta['pct_offset'] + 1 + depts.index(d)}"
    out.append(_q(rng, split, "bd_pct", a, V[a], dept=d, month=MONTH_NAMES[mo]))
    var = {dd: [V[f"Actual!{L(k + 2)}{row[dd]}"] - V[f"Budget!{L(k + 2)}{row[dd]}"] for k in range(12)] for dd in depts}
    for _ in range(8):
        q = rng.randrange(4)
        sums = {dd: sum(var[dd][3 * q:3 * q + 3]) for dd in depts}
        top = sorted(sums.values(), reverse=True)
        if top[0] > 0 and top[0] - top[1] > 0.02 * abs(top[0]):
            best = max(sums, key=sums.get)
            out.append(_q(rng, split, "bd_over_q", f"Variance!B{row[best]}", best, q=q + 1, m1=MONTHS[3 * q],
                          m3=MONTHS[3 * q + 2]))
            break
    q = rng.randrange(4)
    tot = sum(sum(var[dd][3 * q:3 * q + 3]) for dd in depts)
    out.append(_q(rng, split, "bd_total_var_q", "Variance!B2", tot, q=q + 1, m1=MONTHS[3 * q], m3=MONTHS[3 * q + 2]))
    d = rng.choice(depts)
    out.append(_q(rng, split, "bd_months_over", f"Variance!B{row[d]}", sum(1 for v in var[d] if v > 0), dept=d))
    return out


# ------------------------------------------------------------------------------------------------ real workbooks
def _ref(a: str) -> str:
    sh, c = a.rsplit("!", 1)
    return (f"'{sh}'" if any(ch in sh for ch in " -#&()'+,.") else sh) + "!" + c


def real_questions(rng, split, m, meta, path, recalc, n_inputs=3, n_whatif=2) -> list[dict]:
    out = []
    forms = sorted(m.formulas)
    rng.shuffle(forms)
    picked_sheets = defaultdict(int)
    for a in forms:
        if len([q for q in out if q["type"] == "rw_inputs"]) >= n_inputs:
            break
        if not _num(m.values.get(a)):
            continue
        direct = m.precedents(a)
        if not direct or not any(p in m.formulas for p in direct) or len(direct) > 60:
            continue
        tp = m.transitive_precedents(a, limit=5000)
        ins = sorted(p for p in tp if m.is_typed_number(p))
        sh = a.split("!")[0]
        if not 2 <= len(ins) <= 25 or picked_sheets[sh] >= 2:
            continue
        picked_sheets[sh] += 1
        out.append(_q(rng, split, "rw_inputs", a, ins, target=_ref(a)))
    # what-if: a typed input, an output two or more formula steps away whose recalculated value moves
    inputs = [a for a in m.values if m.is_typed_number(a) and m.values[a] not in (0, 0.0)]
    rng.shuffle(inputs)
    tries = 0
    base = None
    for inp in inputs:
        if len([q for q in out if q["type"] == "rw_whatif"]) >= n_whatif or tries >= 8:
            break
        d1 = m.dependents(inp)
        far = sorted(m.dependents(inp, transitive=True) - d1)
        far = [o for o in far if _num(m.values.get(o)) is not None]
        if not d1 or not far:
            continue
        o = rng.choice(far)
        tries += 1
        old = m.values[inp]
        new = round(old * rng.choice([1.25, 0.8, 1.5]), 6)
        if isinstance(old, int) or float(old).is_integer():
            new = float(round(new))
            if new == old:
                continue
        if base is None:
            base = recalc({})
        cached = _num(m.values.get(o))
        b = _num(base.get(o))
        if b is None or cached is None or abs(b - cached) > 1e-6 * max(1, abs(cached)):
            continue            # LibreOffice does not reproduce the file's own value: skip, the truth would be unsure
        after = recalc({inp: new})
        v = _num(after.get(o))
        if v is None or abs(v - b) <= 1e-9 * max(1, abs(b)):
            continue
        fmt = (lambda x: str(int(x)) if float(x).is_integer() else repr(x))
        out.append(_q(rng, split, "rw_whatif", o, v, inp=_ref(inp), out=_ref(o), old=fmt(old), new=fmt(new)))
    return out


GENERATORS = {"opmodel": opmodel_questions, "ledger": ledger_questions, "budget": budget_questions,
              "real": real_questions}
