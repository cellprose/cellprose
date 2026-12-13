"""Build a bench2 split: workbooks (recalculated with LibreOffice so they carry cached values), questions with ground
truth, and a manifest with SHA-256 checksums.

  python3 benchmarks/bench2/build.py dev                      -> benchmarks/bench2/dev/
  python3 benchmarks/bench2/build.py heldout --seed-file F --out DIR

The dev split uses a public seed and the dev wording pool. The held-out split uses a private seed (kept outside the
repository), the held-out wording pool, and real workbooks that no question set, benchmark run or arm has used: the
Damodaran models in the project's real-workbooks folder that appear in no corpus manifest (E20 and E23 only parsed
them). The published held-out corpus (realworld2) is not used, because E37 closed it to new arms. Only the held-out
checksums are committed. Build it after the arms are frozen.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parents[2] / "src"))

from bench2.families import FAMILIES  # noqa: E402
from bench2.questions import GENERATORS  # noqa: E402
from cellprose.engine import engine  # noqa: E402
from cellprose.engine.model import load  # noqa: E402

DEV_SEED = 20261202
PLAN = {   # split -> list of (family, size); real workbooks come from `REAL`
    "dev": [("opmodel", "s"), ("opmodel", "m"), ("opmodel", "l"), ("opmodel", "m"), ("ledger", "s"), ("ledger", "m"),
            ("budget", "s"), ("budget", "m")],
    "heldout": [("opmodel", "s"), ("opmodel", "m"), ("opmodel", "m"), ("opmodel", "l"), ("opmodel", "l"),
                ("opmodel", "s"), ("ledger", "s"), ("ledger", "m"), ("ledger", "l"), ("budget", "s"), ("budget", "m"),
                ("budget", "l")],
}
REAL = {"dev": (None, 0), "heldout": ("pool", 4)}
POOL_DIR = Path("/mnt/project-files/real-workbooks/files")
# The four Damodaran models that no question set, benchmark run or arm has used, including the earlier research
# held-out (E43, which drew dam_capbudg, dam_ctryprem, dam_evavaln and dam_wacccalc from the same folder).
HELDOUT_POOL = ["dam_cfroi.xlsx", "dam_distress.xlsx", "dam_fcff3st.xlsx", "dam_lboval.xlsx"]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def content_sha(p: Path) -> str:
    """SHA-256 over the parts of an .xlsx (name and bytes, in name order), leaving out docProps/core.xml, where openpyxl
    writes the save time. A rebuilt generated workbook matches it; its file hash does not."""
    import zipfile
    h = hashlib.sha256()
    with zipfile.ZipFile(p) as z:
        for name in sorted(z.namelist()):
            if name != "docProps/core.xml":
                h.update(name.encode() + b"\0" + z.read(name))
    return h.hexdigest()


def build(split: str, seed: int, out: Path):
    from cellprose.recalc import recalc_copy
    rng = random.Random(seed)
    (out / "workbooks").mkdir(parents=True, exist_ok=True)
    (out / "questions").mkdir(parents=True, exist_ok=True)
    manifest = {}
    jobs = [(fam, size, None) for fam, size in PLAN[split]]
    corpus, n_real = REAL[split]
    if corpus == "pool":
        src_of = {f: POOL_DIR / f for f in HELDOUT_POOL}
        names = [f for f in HELDOUT_POOL if load(src_of[f]).stats()["formulas"] >= 50]
        jobs += [("real", None, n) for n in rng.sample(names, n_real)]
    for i, (fam, size, src) in enumerate(jobs):
        name = f"b2{split[0]}_{i:02d}_{fam}" + (f"_{size}" if size else "")
        dest = out / "workbooks" / f"{name}.xlsx"
        wrng = random.Random(f"{seed}:{name}")
        meta = {"family": fam}
        if fam == "real":
            shutil.copy(src_of[src], dest)
            meta["source"] = f"real-workbooks/files/{src}"
        else:
            raw = out / "workbooks" / f"{name}.raw.xlsx"
            meta = FAMILIES[fam](wrng, raw, size)
            rc = recalc_copy(raw)
            shutil.copy(rc, dest)
            shutil.rmtree(rc.parent, ignore_errors=True)
            raw.unlink()
        m = load(dest)

        def recalc(edits, _p=dest):
            return engine._recalc_with(_p, edits or None)
        qs = GENERATORS[fam](wrng, split, m, meta, dest, recalc)
        for j, q in enumerate(qs):
            q["id"] = f"q{j + 1}"
        (out / "questions" / f"{name}.json").write_text(json.dumps(qs, indent=1, default=str))
        manifest[name] = {"family": fam, "size": size, "source": meta.get("source"), "file": dest.name,
                          "sha256": sha(dest), "content_sha256": content_sha(dest), "questions": len(qs),
                          **m.stats()}
        print(f"{name}: {len(qs)} questions, {m.stats()['formulas']} formulas", flush=True)
    (out / "manifest.json").write_text(json.dumps({"split": split, "seed": seed if split == "dev" else "private",
                                                   "workbooks": manifest}, indent=1))
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev", "heldout"])
    ap.add_argument("--seed-file")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.split == "dev":
        build("dev", DEV_SEED, Path(a.out) if a.out else HERE.parent / "dev")
    else:
        if not a.seed_file or not a.out:
            raise SystemExit("held-out needs --seed-file and --out (outside the repository)")
        build("heldout", int(Path(a.seed_file).read_text().strip()), Path(a.out))
