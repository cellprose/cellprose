"""Seeded workbook families for bench2. Each builder writes an .xlsx with live formulas (no cached values; build.py
recalculates it with LibreOffice so the file carries values, as one saved by Excel would) and returns metadata that
the question generators use: where things are and which anomalies were planted.

  opmodel(rng, path, size)   operating model: Assumptions, Revenue, P&L, Cash Flow, DCF, Summary (5-8 years,
                             3-6 segments); plants one typed override, one pattern-breaking formula, one hidden literal
  ledger(rng, path, size)    transaction ledger (1,500-6,000 rows) with a customer list and a SUMIFS summary
  budget(rng, path, size)    budget vs actual by department and month, with variance tables

Nothing here reads a model's output; the planted anomalies are recorded so the scorer knows the truth.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter as L

SEGMENTS = ["Retail", "Wholesale", "Online", "Services", "Licensing", "Hardware", "Consulting", "Maintenance",
            "Subscriptions", "Training"]
PRODUCTS = {"Anvil": 120.0, "Bracket": 14.5, "Cable": 6.25, "Drill": 89.0, "Engine": 1450.0, "Filter": 22.0,
            "Gasket": 3.4, "Hinge": 5.75, "Inverter": 310.0, "Jack": 64.0, "Kiln": 2200.0, "Lathe": 3900.0}
REGIONS = ["North", "South", "East", "West", "Central"]
DEPARTMENTS = ["Sales", "Marketing", "Engineering", "Operations", "Finance", "Legal", "HR", "Support", "IT",
               "Procurement"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ------------------------------------------------------------------------------------------------ operating model
def opmodel(rng, path: Path, size: str = "m") -> dict:
    ny = {"s": 5, "m": 6, "l": 8}[size]
    k = {"s": 3, "m": 4, "l": 6}[size]
    y0 = rng.choice([2024, 2025, 2026])
    years = [y0 + i for i in range(ny)]
    segs = rng.sample(SEGMENTS, k)
    col = {y: L(3 + i) for i, y in enumerate(years)}            # years in C, D, ...
    last = col[years[-1]]
    wb = Workbook()
    A = wb.active
    A.title = "Assumptions"
    A["A1"] = "Key assumptions"
    A["A3"], A["B3"], A["C3"] = "Segment", f"Base revenue ({y0})", "Annual growth"
    base, growth = {}, {}
    for i, s in enumerate(segs):
        r = 4 + i
        base[s] = float(rng.randrange(800, 9000) * 10)
        growth[s] = round(rng.uniform(-0.02, 0.14), 3)
        A[f"A{r}"], A[f"B{r}"], A[f"C{r}"] = s, base[s], growth[s]
    seg_row = {s: 4 + i for i, s in enumerate(segs)}
    r = 4 + k + 1
    scal = {}
    for key, label, val in [("cogs", "COGS % of revenue", round(rng.uniform(0.35, 0.6), 3)),
                            ("sm", "Sales & marketing % of revenue", round(rng.uniform(0.05, 0.15), 3)),
                            ("rd", "R&D % of revenue", round(rng.uniform(0.03, 0.12), 3)),
                            ("ga", f"G&A ({y0})", float(rng.randrange(200, 1500) * 10)),
                            ("gag", "G&A growth", round(rng.uniform(0.01, 0.05), 3)),
                            ("da", "D&A % of revenue", round(rng.uniform(0.02, 0.06), 3)),
                            ("tax", "Tax rate", rng.choice([0.21, 0.25, 0.28, 0.3])),
                            ("capex", "Capex % of revenue", round(rng.uniform(0.03, 0.09), 3)),
                            ("nwc", "Net working capital % of revenue", round(rng.uniform(0.05, 0.15), 3)),
                            ("dr", "Discount rate", rng.choice([0.08, 0.09, 0.1, 0.11, 0.12])),
                            ("tg", "Terminal growth", rng.choice([0.015, 0.02, 0.025, 0.03]))]:
        A[f"A{r}"], A[f"B{r}"] = label, val
        scal[key] = (f"B{r}", label, val)
        r += 1

    def asm(key):
        return f"Assumptions!$B${scal[key][0][1:]}"

    # Revenue build
    R = wb.create_sheet("Revenue")
    R["A1"] = "Revenue build"
    R["A3"] = "Segment"
    for y in years:
        R[f"{col[y]}3"] = y
    for s in segs:
        rr = seg_row[s]
        R[f"A{rr}"] = s
        for i, y in enumerate(years):
            c = col[y]
            R[f"{c}{rr}"] = f"=Assumptions!$B${seg_row[s]}" if i == 0 else \
                f"={col[years[i - 1]]}{rr}*(1+Assumptions!$C${seg_row[s]})"
    tot = 4 + k
    R[f"A{tot}"] = "Total revenue"
    for y in years:
        R[f"{col[y]}{tot}"] = f"=SUM({col[y]}4:{col[y]}{tot - 1})"

    # P&L
    P = wb.create_sheet("P&L")
    P["A1"] = "Income statement"
    P["A3"] = "Line item"
    for y in years:
        P[f"{col[y]}3"] = y
    lines = ["Revenue", "COGS", "Gross profit", "Sales & marketing", "R&D", "G&A", "EBITDA", "D&A", "EBIT",
             "Interest expense", "Pre-tax income", "Tax", "Net income", "EBITDA margin"]
    pl = {name: 4 + i for i, name in enumerate(lines)}
    for name, rr in pl.items():
        P[f"A{rr}"] = name
    interest = float(-rng.randrange(20, 120) * 10)
    for i, y in enumerate(years):
        c = col[y]
        f = {"Revenue": f"=Revenue!{c}{tot}", "COGS": f"=-{c}4*{asm('cogs')}", "Gross profit": f"={c}4+{c}5",
             "Sales & marketing": f"=-{c}4*{asm('sm')}", "R&D": f"=-{c}4*{asm('rd')}",
             "G&A": f"=-{asm('ga')}" if i == 0 else f"={col[years[i - 1]]}9*(1+{asm('gag')})",
             "EBITDA": f"={c}6+{c}7+{c}8+{c}9", "D&A": f"=-{c}4*{asm('da')}", "EBIT": f"={c}10+{c}11",
             "Interest expense": interest, "Pre-tax income": f"={c}12+{c}13",
             "Tax": f"=-MAX(0,{c}14*{asm('tax')})", "Net income": f"={c}14+{c}15", "EBITDA margin": f"={c}10/{c}4"}
        for name, rr in pl.items():
            P[f"{c}{rr}"] = f[name]

    # Cash flow
    C = wb.create_sheet("Cash Flow")
    C["A1"] = "Free cash flow"
    C["A3"] = "Line item"
    for y in years:
        C[f"{col[y]}3"] = y
    cf = {n: 4 + i for i, n in enumerate(["EBITDA", "Taxes paid", "Capex", "Net working capital",
                                         "Change in working capital", "Free cash flow"])}
    for n, rr in cf.items():
        C[f"A{rr}"] = n
    for i, y in enumerate(years):
        c = col[y]
        C[f"{c}4"] = f"='P&L'!{c}10"
        C[f"{c}5"] = f"='P&L'!{c}15"
        C[f"{c}6"] = f"=-'P&L'!{c}4*{asm('capex')}"
        C[f"{c}7"] = f"='P&L'!{c}4*{asm('nwc')}"
        C[f"{c}8"] = f"=-{c}7" if i == 0 else f"=-({c}7-{col[years[i - 1]]}7)"
        C[f"{c}9"] = f"={c}4+{c}5+{c}6+{c}8"

    # DCF
    D = wb.create_sheet("DCF")
    D["A1"] = "Discounted cash flow"
    D["A3"] = "Line item"
    for y in years:
        D[f"{col[y]}3"] = y
    D["A4"], D["A5"], D["A6"], D["A7"] = "Period", "Free cash flow", "Discount factor", "Present value"
    for i, y in enumerate(years):
        c = col[y]
        D[f"{c}4"] = 1 if i == 0 else f"={col[years[i - 1]]}4+1"
        D[f"{c}5"] = f"='Cash Flow'!{c}9"
        D[f"{c}6"] = f"=1/(1+{asm('dr')})^{c}4"
        D[f"{c}7"] = f"={c}5*{c}6"
    D["A9"], D["C9"] = "Sum of present values", f"=SUM(C7:{last}7)"
    D["A10"], D["C10"] = "Terminal value", f"={last}5*(1+{asm('tg')})/({asm('dr')}-{asm('tg')})"
    D["A11"], D["C11"] = "Present value of terminal value", f"=C10*{last}6"
    D["A12"], D["C12"] = "Enterprise value", "=C9+C11"

    # Summary
    S = wb.create_sheet("Summary")
    S["A1"] = "Summary"
    S["A3"], S["B3"] = f"Revenue {years[0]}", f"=Revenue!C{tot}"
    S["A4"], S["B4"] = f"Revenue {years[-1]}", f"=Revenue!{last}{tot}"
    S["A5"], S["B5"] = f"Net income {years[-1]}", f"='P&L'!{last}16"
    S["A6"], S["B6"] = "Enterprise value", "=DCF!C12"

    # planted anomalies
    mid = years[1:-1]
    s_o = rng.choice(segs)
    y_o = rng.choice(mid)
    j = years.index(y_o)
    true_val = base[s_o] * (1 + growth[s_o]) ** j
    override_val = float(round(true_val * (1 + rng.choice([-1, 1]) * rng.uniform(0.01, 0.04))))
    R[f"{col[y_o]}{seg_row[s_o]}"] = override_val
    y_i = rng.choice(mid)
    P[f"{col[y_i]}7"] = f"=-{col[y_i]}6*{asm('sm')}"          # reads gross profit instead of revenue
    y_l = rng.choice([y for y in years[1:] if y != y_i] or years[1:])
    lit = round(scal["rd"][2] + rng.choice([-0.01, 0.01]), 3)
    P[f"{col[y_l]}8"] = f"=-{col[y_l]}4*{lit}"                # hard-codes the R&D percentage
    wb.save(path)
    return {"family": "opmodel", "years": years, "col": col, "segments": segs, "seg_row": seg_row,
            "rev_total_row": tot, "pl": pl, "cf": cf, "scal": {k2: list(v) for k2, v in scal.items()},
            "base": base, "growth": growth,
            "anomalies": {"override": [f"Revenue!{col[y_o]}{seg_row[s_o]}"],
                          "inconsistent": [f"P&L!{col[y_i]}7"], "literal": [f"P&L!{col[y_l]}8"]}}


# ------------------------------------------------------------------------------------------------ ledger
def ledger(rng, path: Path, size: str = "m") -> dict:
    n = {"s": 1500, "m": 3000, "l": 6000}[size]
    ncust = {"s": 60, "m": 120, "l": 200}[size]
    year = rng.choice([2024, 2025])
    wb = Workbook()
    T = wb.active
    T.title = "Transactions"
    head = ["Date", "Invoice", "Customer", "Region", "Product", "Qty", "Unit price", "Amount", "Status", "Month"]
    for i, h in enumerate(head):
        T.cell(row=1, column=i + 1, value=h)
    custs = [f"C-{1000 + i}" for i in range(ncust)]
    names = _names(rng, ncust)
    cregion = {c: rng.choice(REGIONS) for c in custs}
    cseg = {c: rng.choice(["Enterprise", "Mid-market", "Small business"]) for c in custs}
    prods = list(PRODUCTS)
    rows = []
    start = dt.date(year, 1, 1)
    days = sorted(rng.randrange(0, 365) for _ in range(n))
    for i in range(n):
        d = start + dt.timedelta(days=days[i])
        c = rng.choice(custs)
        p = rng.choice(prods)
        q = rng.randrange(1, 60)
        up = round(PRODUCTS[p] * rng.uniform(0.95, 1.05), 2)
        st = rng.choices(["Paid", "Open", "Overdue"], [0.7, 0.2, 0.1])[0]
        r = i + 2
        rows.append({"row": r, "date": d, "inv": f"INV-{20000 + i * 3 + rng.randrange(3)}", "cust": c,
                     "region": cregion[c], "prod": p, "qty": q, "price": up, "amount": round(q * up, 2),
                     "status": st, "month": d.month})
        vals = [dt.datetime(d.year, d.month, d.day), rows[-1]["inv"], c, cregion[c], p, q, up, f"=F{r}*G{r}", st,
                f"=MONTH(A{r})"]
        for j, v in enumerate(vals):
            T.cell(row=r, column=j + 1, value=v)
        T.cell(row=r, column=1).number_format = "yyyy-mm-dd"
    K = wb.create_sheet("Customers")
    for j, h in enumerate(["Customer", "Name", "Region", "Segment"]):
        K.cell(row=1, column=j + 1, value=h)
    for i, c in enumerate(custs):
        for j, v in enumerate([c, names[i], cregion[c], cseg[c]]):
            K.cell(row=i + 2, column=j + 1, value=v)
    S = wb.create_sheet("Summary")
    S["A1"] = f"Sales by region and month, {year}"
    S["A2"] = "Region"
    for m in range(12):
        S.cell(row=2, column=m + 2, value=m + 1)
    S.cell(row=2, column=14, value="Total")
    last = n + 1
    for i, reg in enumerate(REGIONS):
        r = 3 + i
        S.cell(row=r, column=1, value=reg)
        for m in range(12):
            c = L(m + 2)
            S.cell(row=r, column=m + 2, value=f"=SUMIFS(Transactions!$H$2:$H${last},Transactions!$D$2:$D${last},"
                                               f"$A{r},Transactions!$J$2:$J${last},{c}$2)")
        S.cell(row=r, column=14, value=f"=SUM(B{r}:M{r})")
    rt = 3 + len(REGIONS)
    S.cell(row=rt, column=1, value="Total")
    for m in range(13):
        c = L(m + 2)
        S.cell(row=rt, column=m + 2, value=f"=SUM({c}3:{c}{rt - 1})")
    wb.save(path)
    return {"family": "ledger", "year": year, "rows": rows, "customers": custs, "names": dict(zip(custs, names)),
            "cregion": cregion, "cseg": cseg, "summary_rows": {reg: 3 + i for i, reg in enumerate(REGIONS)},
            "summary_total_row": rt}


def _names(rng, n):
    first = ["Acme", "Birch", "Cobalt", "Delta", "Ember", "Falcon", "Granite", "Harbor", "Iris", "Juniper", "Kestrel",
             "Lumen", "Maple", "Nimbus", "Onyx", "Pioneer", "Quartz", "Raven", "Summit", "Tidal"]
    second = ["Foods", "Logistics", "Labs", "Motors", "Textiles", "Energy", "Retail", "Systems", "Works", "Partners"]
    out, seen = [], set()
    while len(out) < n:
        nm = f"{rng.choice(first)} {rng.choice(second)}"
        if nm in seen:
            nm = f"{nm} {len(out)}"
        seen.add(nm)
        out.append(nm)
    return out


# ------------------------------------------------------------------------------------------------ budget vs actual
def budget(rng, path: Path, size: str = "m") -> dict:
    nd = {"s": 6, "m": 8, "l": 10}[size]
    depts = rng.sample(DEPARTMENTS, nd)
    wb = Workbook()
    out = {"family": "budget", "departments": depts, "budget": {}, "actual": {}}
    for title, key in (("Budget", "budget"), ("Actual", "actual")):
        ws = wb.active if title == "Budget" else wb.create_sheet(title)
        ws.title = title
        ws["A1"] = "Department"
        for m, name in enumerate(MONTHS):
            ws.cell(row=1, column=m + 2, value=name)
        ws.cell(row=1, column=14, value="Full year")
        for i, d in enumerate(depts):
            r = i + 2
            ws.cell(row=r, column=1, value=d)
            lvl = rng.randrange(20, 400) * 100
            vals = []
            for m in range(12):
                if key == "budget":
                    v = float(round(lvl * rng.uniform(0.9, 1.1), -2))
                else:
                    v = float(round(out["budget"][d][m] * rng.uniform(0.85, 1.18), 0))
                vals.append(v)
                ws.cell(row=r, column=m + 2, value=v)
            ws.cell(row=r, column=14, value=f"=SUM(B{r}:M{r})")
            out[key][d] = vals
        rt = nd + 2
        ws.cell(row=rt, column=1, value="Total")
        for m in range(13):
            c = L(m + 2)
            ws.cell(row=rt, column=m + 2, value=f"=SUM({c}2:{c}{rt - 1})")
    V = wb.create_sheet("Variance")
    V["A1"] = "Actual minus budget"
    for m, name in enumerate(MONTHS):
        V.cell(row=1, column=m + 2, value=name)
    V.cell(row=1, column=14, value="Full year")
    for i, d in enumerate(depts):
        r = i + 2
        V.cell(row=r, column=1, value=d)
        for m in range(13):
            c = L(m + 2)
            V.cell(row=r, column=m + 2, value=f"=Actual!{c}{r}-Budget!{c}{r}")
    off = nd + 4
    V.cell(row=off, column=1, value="Variance as a share of budget")
    for m, name in enumerate(MONTHS):
        V.cell(row=off, column=m + 2, value=name)
    V.cell(row=off, column=14, value="Full year")
    for i, d in enumerate(depts):
        r = off + 1 + i
        V.cell(row=r, column=1, value=d)
        for m in range(13):
            c = L(m + 2)
            V.cell(row=r, column=m + 2, value=f"=IF(Budget!{c}{i + 2}=0,0,{c}{i + 2}/Budget!{c}{i + 2})")
    wb.save(path)
    out["row"] = {d: i + 2 for i, d in enumerate(depts)}
    out["pct_offset"] = off
    return out


FAMILIES = {"opmodel": opmodel, "ledger": ledger, "budget": budget}
