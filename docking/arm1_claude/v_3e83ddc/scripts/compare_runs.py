"""D061: per-seed comparison of two engine-A run folders (R002 flags off vs R002 on release_pre_add4).

For every seed_NNN present in both: every output file of the seed is compared. CSV: same rows/order; columns present
in both compared exactly (strings) or as floats with |a-b| <= tol; columns only in one side listed (the new ADD-4
outputs). JSON: keys present in both compared (run_signature ignored), keys only on one side listed.
Usage: python scripts/compare_runs.py A B [--tol 0]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

IGNORE_KEYS = {"run_signature"}


def cmp_json(a, b, tol):
    ja, jb = json.loads(a.read_text()), json.loads(b.read_text())
    diffs, only = [], sorted(set(ja) ^ set(jb))
    for k in sorted(set(ja) & set(jb) - IGNORE_KEYS):
        x, y = ja[k], jb[k]
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
            if abs(x - y) > tol:
                diffs.append((k, x, y))
        elif x != y:
            diffs.append((k, str(x)[:80], str(y)[:80]))
    return diffs, only


def cmp_csv(a, b, tol):
    da, db = pd.read_csv(a), pd.read_csv(b)
    only = sorted(set(da.columns) ^ set(db.columns))
    if len(da) != len(db):
        return [("n_rows", len(da), len(db))], only
    diffs = []
    for c in [c for c in da.columns if c in db.columns and c not in IGNORE_KEYS]:
        x, y = da[c], db[c]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            xa, ya = x.to_numpy(float), y.to_numpy(float)
            bad = ~((np.isnan(xa) & np.isnan(ya)) | (np.abs(xa - ya) <= tol))
        else:
            bad = (x.astype(str) != y.astype(str)).to_numpy()
        if bad.any():
            diffs.append((c, int(bad.sum()), "rows differ"))
    return diffs, only


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--tol", type=float, default=0.0)
    ap.add_argument("--out", default=None)
    o = ap.parse_args(argv)
    A, B = Path(o.a), Path(o.b)
    seeds = sorted({p.name for p in A.glob("seed_*")} & {p.name for p in B.glob("seed_*")})
    rows, extra = [], {}
    for s in seeds:
        files = sorted({p.name for p in (A / s).iterdir()} | {p.name for p in (B / s).iterdir()})
        for f in files:
            fa, fb = A / s / f, B / s / f
            if not (fa.exists() and fb.exists()):
                extra.setdefault(("file_only_in", "A" if fa.exists() else "B", f), 0)
                extra[("file_only_in", "A" if fa.exists() else "B", f)] += 1
                continue
            if fa.read_bytes() == fb.read_bytes():
                continue
            d, only = (cmp_json if f.endswith(".json") else cmp_csv)(fa, fb, o.tol)
            for k in only:
                extra.setdefault(("field_only_in_one", f, k), 0)
                extra[("field_only_in_one", f, k)] += 1
            for x in d:
                rows.append((s, f) + tuple(x))
    print(f"seeds compared: {len(seeds)}; seeds with value differences: {len({r[0] for r in rows})}; "
          f"differing (seed, file, field) entries: {len(rows)}")
    for k, n in sorted(extra.items()):
        print("  ", k, "in", n, "seeds")
    for r in rows[:30]:
        print("  DIFF", r)
    if o.out:
        pd.DataFrame(rows, columns=["seed", "file", "field", "a", "b"][:max(5, 0)] if rows else
                     ["seed", "file", "field", "a", "b"]).to_csv(o.out, index=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
