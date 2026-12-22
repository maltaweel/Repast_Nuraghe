"""HAUL10 / ADD-2: rebuild site_haul.csv for another minimum haul without re-running the route search.

In scripts/compute_haul.py the minimum haul enters only `haul_flatm` and `flag`:
  on_own_outcrop / unreachable / local_quarry_assumed: haul_flatm = mh
  otherwise: flag = "min_haul" if raw < mh else "ok"; haul_flatm = max(raw, mh)
  D024 overrides (config haul_overrides): their own haul_flatm if set, else mh; flag keeps "|override".
Every other column (raw cost, class, source cell, lengths, DEM) does not depend on it. The script first checks
that re-flooring the SOURCE at its own build value reproduces it exactly, then writes with compute_haul's writer
call (float_format %.2f).

Usage: python scripts/refloor_haul.py SRC.csv DST.csv --built-mh 15 --mh 10 [--config config.yaml]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]


def refloor(df, mh, overrides):
    out = df.copy()
    base = out["flag"].astype(str).str.replace("|override", "", regex=False)
    fixed = base.isin(["on_own_outcrop", "unreachable", "local_quarry_assumed"])
    raw = out["haul_raw_flatm"].astype(float)
    newflag = np.where(fixed, base, np.where(raw < mh, "min_haul", "ok"))
    out["haul_flatm"] = np.where(fixed, float(mh), np.maximum(raw, float(mh)))
    out["flag"] = newflag
    for uid, ov in (overrides or {}).items():
        ov = dict(ov)
        m = out["UID"] == uid
        if int(m.sum()) != 1:
            raise ValueError(f"override {uid} matches {int(m.sum())} rows")
        out.loc[m, "haul_flatm"] = float(ov.get("haul_flatm", mh))
        out.loc[m, "flag"] = str(ov.get("flag", out.loc[m, "flag"].iat[0])) + "|override"
    return out


def write_bytes(df):
    b = io.StringIO()
    df.to_csv(b, index=False, float_format="%.2f")
    return b.getvalue().encode()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--built-mh", type=float, required=True)
    ap.add_argument("--mh", type=float, required=True)
    ap.add_argument("--config", default="config.yaml")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(ROOT / a.config))
    ovr = cfg.get("haul_overrides") or {}
    src = Path(a.src)
    df = pd.read_csv(src, keep_default_na=True)
    again = write_bytes(refloor(df, a.built_mh, ovr))
    if again != src.read_bytes():
        sys.exit(f"re-flooring {src} at its build value {a.built_mh} does not reproduce it")
    data = write_bytes(refloor(df, a.mh, ovr))
    Path(a.dst).parent.mkdir(parents=True, exist_ok=True)
    Path(a.dst).write_bytes(data)
    rec = {"src": str(src), "src_sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
           "dst_sha256": hashlib.sha256(data).hexdigest(), "built_min_haul": a.built_mh, "min_haul": a.mh,
           "reproduced_at_built_value": True, "rows": int(len(df))}
    Path(a.dst).with_suffix(".refloor.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
