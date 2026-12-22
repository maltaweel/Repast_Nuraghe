"""D058 (the lead, 5 Nov 2026, gate item 3): the per-site rails rule is decided by the site's dry-ground route, i.e. the
least-cost route on the mu 0.38 surface from the snapped site cell to the nearest outcrop of the site's stone set
(PARAMETERS.md 22: rails where the sledge route (mu 0.38 route length) > long_min_haul_m), not by face 0's length on
the mu 0.3 surface.

Writes <face table dir>/site_rails_mu038.csv (UID, L038_m, C038_route, cls038, on_outcrop038) and a sidecar json
(sha256 + inputs). The route search is engine B's lcp kernel (model_b/prep_haul.lcp_tables "lcp_mu038", the table
the lead gated as haul_lcp_mu038.csv) run with the face table's own stone-set file, so the headline file equals
haul_lcp_mu038.csv on L (checked) and the stones7 variant uses the stones7 sets.

Usage:
  python scripts/prep_site_rails.py --faces data/processed/add2/site_faces.parquet
  python scripts/prep_site_rails.py --faces data/processed/add2/stones7/site_faces.parquet \
      --stone-sets data/processed/add2/stones7/site_stone_sets_stones7.csv
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from model_b import prep_haul  # noqa: E402

OUT_NAME = "site_rails_mu038.csv"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--faces", required=True)
    ap.add_argument("--stone-sets", default=None, help="default: config.yaml inputs.stone_sets_csv")
    a = ap.parse_args(argv)
    faces = (ROOT / a.faces).resolve()
    sets = (ROOT / a.stone_sets).resolve() if a.stone_sets else None
    t = prep_haul.lcp_tables(["lcp_mu038"], sets_csv=sets)["lcp_mu038"]
    df = pd.DataFrame({"UID": t["UID"], "L038_m": t["L"].astype(float), "C038_route": t["C"].astype(int),
                       "cls038": t["cls"].astype(str), "on_outcrop038": t["on_outcrop"].astype(bool)})
    f = pd.read_parquet(faces, columns=["UID"])
    if set(df["UID"]) != set(f["UID"]):
        sys.exit("site set differs from the face table")
    out = faces.parent / OUT_NAME
    df.to_csv(out, index=False, float_format="%.6f")
    sets_path = sets or ROOT / prep_haul.load_yaml(ROOT / "config.yaml")["inputs"]["stone_sets_csv"]
    rec = {"table": OUT_NAME, "rows": int(len(df)), "sha256": sha(out),
           "inputs": {"site_faces": sha(faces), "stone_sets": sha(sets_path),
                      "raster_mu038": sha(ROOT / prep_haul.RASTERS[0.38])},
           "built_by": "scripts/prep_site_rails.py (model_b.prep_haul.lcp_tables lcp_mu038)", "decision": "D058"}
    out.with_suffix(".json").write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
