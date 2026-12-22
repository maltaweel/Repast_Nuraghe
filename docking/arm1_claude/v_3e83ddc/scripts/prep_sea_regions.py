"""OP085 / O15: outcrop region (face_id of the face table) of every reference sea quarry cell.

The reference sea tables (data/inputs/sea_sets/) give the sea face's quarry as a raster cell (quarry_row,
quarry_col) and a region id in the REFERENCE's numbering (quarry_region), which is not the face table's face_id
(D046: "face ids are numbered differently"). To count a sea face and a land face of the same outcrop region as ONE
face (one setup, imitation by region), this script labels the outcrop regions exactly as scripts/prep_faces.py does
(8-connected components per class of the face table's stone sets, global ids 1.. in class order, then label order)
and reads the label at every sea quarry cell of every sea set.

Checks: (1) every land face of the face table has its own face_id at its src cell (the labelling equals prep_faces');
(2) the class at each sea quarry cell equals the row's quarry_stone.

Usage: python scripts/prep_sea_regions.py [--config config.yaml]      -> next to the config's face table (data/processed/add2/sea_face_regions.csv)
       python scripts/prep_sea_regions.py --config data/processed/add2/stones7/prep_config.yaml
                                                                        -> data/processed/add2/stones7/sea_face_regions.csv
Output columns: quarry_row, quarry_col, quarry_stone, face_id (0 = the cell is on no outcrop of the table's classes).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _p(root, rel):
    q = Path(rel)
    return q if q.is_absolute() else root / q


def main(argv=None):
    import geopandas as gpd
    import rasterio
    from rasterio.features import rasterize
    from scipy import ndimage

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    a = ap.parse_args(argv)
    cfg_path = _p(ROOT, a.config)
    cfg = yaml.safe_load(cfg_path.read_text())
    root = ROOT
    faces_path = _p(root, cfg["outputs"]["site_faces_parquet"])
    sets = pd.read_csv(_p(root, cfg["inputs"]["stone_sets_csv"]))
    classes = sorted({c for s in sets["stone_set"] for c in s.split("; ")})
    with rasterio.open(_p(root, cfg["inputs"]["drag_cost_tif"])) as r:
        transform, shape = r.transform, (r.height, r.width)
    lith = gpd.read_file(_p(root, cfg["inputs"]["lithology_shp"]))
    fld = cfg["inputs"]["lithology_field"]
    cls_r = np.zeros(shape, dtype=np.uint8)
    face_r = np.zeros(shape, dtype=np.int32)
    off = 0
    for ci, cls in enumerate(classes):  # = scripts/prep_faces.py main(), "Faces" block
        geoms = [g for g in lith.loc[lith[fld] == cls, "geometry"] if g is not None and not g.is_empty]
        m = rasterize(((g, 1) for g in geoms), out_shape=shape, transform=transform, fill=0,
                      all_touched=False, dtype="uint8").astype(bool)
        lab, n = ndimage.label(m, structure=np.ones((3, 3), dtype=int))
        cls_r[m] = ci + 1
        face_r[m] = lab[m] + off
        off += n
        del m, lab
    # check (1): the face table's land faces carry this labelling
    f = pd.read_parquet(faces_path, columns=["mode", "face_id", "src_x", "src_y", "C03"])
    f = f[(f["mode"] == "land") & (f["face_id"] > 0)]
    rr = np.floor((f["src_y"].to_numpy() - transform.f) / transform.e).astype(int)
    cc = np.floor((f["src_x"].to_numpy() - transform.c) / transform.a).astype(int)
    got = face_r[rr, cc]
    bad = int((got != f["face_id"].to_numpy()).sum())
    if bad:
        sys.exit(f"labelling differs from the face table at {bad} of {len(f)} land faces")
    # sea quarry cells of every sea set
    rows = set()
    for fp in sorted((root / ((cfg.get("model") or {}).get("sea_sets_dir") or "data/inputs/sea_sets")).glob("*/sites_haul_sea*kn.csv")):
        s = pd.read_csv(fp, usecols=["mode", "quarry_row", "quarry_col", "quarry_stone"])
        s = s[s["mode"] == "sea"]
        rows |= {(int(r_), int(c_), str(st)) for r_, c_, st in zip(s["quarry_row"], s["quarry_col"], s["quarry_stone"])}
    out = []
    for r_, c_, st in sorted(rows):
        fid = int(face_r[r_, c_])
        ci = int(cls_r[r_, c_])
        cls = classes[ci - 1] if ci else ""
        if fid and cls != st:
            sys.exit(f"class at sea quarry cell ({r_},{c_}) is {cls!r}, table says {st!r}")
        out.append((r_, c_, st, fid))
    df = pd.DataFrame(out, columns=["quarry_row", "quarry_col", "quarry_stone", "face_id"])
    dest = faces_path.parent / "sea_face_regions.csv"
    df.to_csv(dest, index=False)
    rec = {"faces_sha256": hashlib.sha256(faces_path.read_bytes()).hexdigest(), "n_cells": len(df),
           "n_on_outcrop": int((df["face_id"] > 0).sum()), "land_faces_checked": int(len(f)), "classes": classes}
    (faces_path.parent / "sea_face_regions.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
