"""OP085 ADD-2: rebuild a face table for another minimum haul without re-running the route search.

In scripts/prep_faces.py the minimum haul (transport.min_haul_flatm) enters ONE column only, the reporting column
trip_h = max(C_site, mh)/drag/3600 + max(L_m, mh)/walk/3600 + load_unload (land faces; trip0 with C = L = 0 for the
D024 overrides and local-quarry rows). The face set (k cheapest by C03), C03/C038/C01, L_m, rails and the relay legs
do not depend on it. This script recomputes trip_h with prep_faces' expression and operation order, after first
checking that the same expression at the table's OWN build value reproduces every stored trip_h bit for bit (so the
result equals a fresh prep_faces.py build at the new value); it then writes the table with prep_faces' writer call.
(A fresh whole-island prep_faces.py build needs ~2.5-3 GB, which the 8 GB cap does not leave while the batch runs.)

Usage: python scripts/refloor_faces.py SRC.parquet DST.parquet --params-from config.yaml --built-mh 100
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prep_common import load_config, load_params  # noqa: E402


def trip(cs, L, mh, vd, vw, lu):
    """prep_faces.land_search: max(cs, mh) / vd / 3600.0 + max(L, mh) / vw / 3600.0 + lu (element-wise, float64)."""
    cs = np.asarray(cs, dtype=np.float64)
    L = np.asarray(L, dtype=np.float64)
    return np.maximum(cs, mh) / vd / 3600.0 + np.maximum(L, mh) / vw / 3600.0 + lu


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--built-mh", type=float, required=True, help="min haul the source table was built with")
    ap.add_argument("--mh", type=float, default=None, help="HAUL10 (D059): the target min haul of a row that sets its own")
    a = ap.parse_args(argv)
    root, cfg = load_config(a.config)
    tp = load_params(root, cfg)["transport"]
    mh = float(tp["min_haul_flatm"])
    vd, vw, lu = float(tp["drag_speed_ms"]), float(tp["return_walk_ms"]), float(tp["load_unload_h"])
    assert mh == float(cfg["parameters"]["min_haul_flatm"]), "config parameters.min_haul_flatm != resolved parameter"
    if a.mh is not None:
        mh = float(a.mh)
    df = pd.read_parquet(a.src)
    land = (df["mode"] == "land").to_numpy()
    if (~land).any():
        sys.exit("the table has own sea rows (their trip uses the sea formula): rebuild with prep_faces.py")
    old = trip(df["C_site"], df["L_m"], a.built_mh, vd, vw, lu)
    bad = int((old != df["trip_h"].to_numpy()).sum())
    if bad:
        sys.exit(f"trip_h at the built min haul {a.built_mh} differs from the stored column at {bad} rows")
    df["trip_h"] = trip(df["C_site"], df["L_m"], mh, vd, vw, lu)
    Path(a.dst).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(a.dst, index=False)
    rec = {"src": str(a.src), "src_sha256": hashlib.sha256(Path(a.src).read_bytes()).hexdigest(),
           "dst_sha256": hashlib.sha256(Path(a.dst).read_bytes()).hexdigest(), "built_min_haul": a.built_mh,
           "min_haul": mh, "rows": int(len(df)), "trip_h_reproduced_at_built_value": True,
           "rows_changed": int((old != df["trip_h"].to_numpy()).sum())}
    print(json.dumps(rec))
    Path(a.dst).with_name("refloor_record.json").write_text(json.dumps(rec, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
