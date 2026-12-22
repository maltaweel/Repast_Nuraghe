"""Synthetic fixture generator matching the INTERFACE part A schema (site_faces.parquet,
site_neighbours.parquet) plus a small site file, stone sets and a config.yaml.

Used by tests only; never touches data/. make_fixture(dir, n_sites, seed) -> path of the fixture config.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
PARAMS = ROOT / "data/inputs/params/parameters_headline.yaml"
CLASSES = ["basalt", "granite", "limestone/marble", "metamorphic", "acid volcanic", "andesite"]
TYPES = ["Nuraghe (generico)", "Nuraghe complesso", "Nuraghe a corridoio (protonuraghe)",
         "Nuraghe non classificato", "Nuraghe scomparso"]


def make_fixture(outdir, n_sites=40, seed=0, extent_m=40000.0, with_sea=True):
    import geopandas as gpd
    from shapely.geometry import Point

    p = yaml.safe_load(open(PARAMS))
    out = Path(outdir)
    (out / "data/processed").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    x0, y0 = 480000.0, 4400000.0
    xs = x0 + rng.uniform(0, extent_m, n_sites)
    ys = y0 + rng.uniform(0, extent_m, n_sites)
    uids = [f"NID{1000000 + 137 * i:07d}" for i in range(n_sites)]
    towers = rng.choice([1, 1, 1, 1, 2, 2, 3, 4, 5, 7], n_sites)
    types = [TYPES[k] for k in rng.integers(0, len(TYPES), n_sites)]
    g = gpd.GeoDataFrame({"UID": uids, "NAME": [f"Fixture {i}" for i in range(n_sites)], "TYPE": types,
                          "COMUNE": "X", "PROVINCIA": "Y", "TWR_N": towers.astype(int),
                          "TWR_FILL": rng.integers(0, 2, n_sites), "STONE_REC": "Non determinato"},
                         geometry=[Point(x, y) for x, y in zip(xs, ys)], crs="EPSG:25832")
    g.to_file(out / "sites.gpkg", layer="sites", driver="GPKG")
    pd.DataFrame({"UID": uids, "stone_set": "; ".join(sorted(p["stone"]["allowed_stones"])),
                  "Q_SRC": "fallback"}).to_csv(out / "site_stone_sets.csv", index=False)

    tr = p["transport"]
    fr = p["cooperation"]["relay_fractions"]
    rows = []
    for i, u in enumerate(uids):
        nland = int(rng.integers(1, p["transport"]["k_quarries"] + 1))
        on0 = bool(rng.random() < 0.5)
        base = 0.0 if on0 else float(rng.choice([50.0, 200.0, 800.0, 2500.0, 9000.0]))
        for r in range(nland):
            C03 = base * (1 + 0.6 * r) + 150.0 * r
            L = C03 * float(rng.uniform(0.9, 1.1))
            rails = L > tr["long_min_haul_m"]
            C038 = round(C03 * float(rng.uniform(1.0, 1.15)))
            C01 = round(C03 * float(rng.uniform(1.05, 1.6)))
            Cs = C01 if rails else C038
            row = {"UID": u, "face_rank": r, "mode": "land", "face_id": int(rng.integers(0, 50)),
                   "source_class": CLASSES[int(rng.integers(0, len(CLASSES)))],
                   "on_outcrop": bool(on0 and r == 0), "snapped": False, "override": False,
                   "C03": float(round(C03)), "C038": float(C038), "C01": float(C01), "L_m": L,
                   "rails": rails, "C_site": float(Cs)}
            for f in fr:
                s = f"f{int(round(f * 100))}"
                if C03 > p["cooperation"]["relay_min_flatm"]:
                    row.update({f"leg1_C_{s}": f * Cs, f"leg1_L_{s}": f * L, f"leg2_C_{s}": (1 - f) * Cs,
                                f"leg2_L_{s}": (1 - f) * L, f"handoff_x_{s}": xs[i], f"handoff_y_{s}": ys[i]})
                else:
                    row.update({f"leg1_C_{s}": np.nan, f"leg1_L_{s}": np.nan, f"leg2_C_{s}": np.nan,
                                f"leg2_L_{s}": np.nan, f"handoff_x_{s}": np.nan, f"handoff_y_{s}": np.nan})
            rows.append(row)
        if with_sea and i % 7 == 3:
            rows.append({"UID": u, "face_rank": nland, "mode": "sea", "face_id": 900 + i,
                         "source_class": "granite", "on_outcrop": False, "snapped": False, "override": False,
                         "C1": 300.0, "L1": 280.0, "sea_km": float(rng.uniform(3, 20)), "C2": 150.0, "L2": 140.0,
                         "hoist_m": float(rng.choice([0.0, 3.0])), "landing_a": 1, "landing_b": 2})
    pd.DataFrame(rows).to_parquet(out / "data/processed/site_faces.parquet", index=False)
    # D058: the per-site rails table; the fixture's dry-ground route = its rank-0 land face (rule unchanged here)
    _f = pd.DataFrame(rows)
    _f0 = _f[(_f["face_rank"] == 0) & (_f["mode"] == "land")]
    pd.DataFrame({"UID": _f0["UID"], "L038_m": _f0["L_m"]}).to_csv(out / "data/processed/site_rails_mu038.csv",
                                                                   index=False)

    R = p["cooperation"]["R_m"]
    nb = []
    for a in range(n_sites):
        for b in range(a + 1, n_sites):
            dm = math.hypot(xs[a] - xs[b], ys[a] - ys[b])
            if dm <= R:
                nb.append({"UID_a": uids[a], "UID_b": uids[b], "dist_km": dm / 1000.0,
                           "walk_h": dm / tr["return_walk_ms"] / 3600.0,
                           "sea_people_h": (dm / 1000.0 / 3.0 if (a + b) % 11 == 0 else None)})
    pd.DataFrame(nb).to_parquet(out / "data/processed/site_neighbours.parquet", index=False)
    cfg = {"inputs": {"sites_gpkg": "sites.gpkg", "sites_layer": "sites", "stone_sets_csv": "site_stone_sets.csv"},
           "model": {"site_faces_parquet": "data/processed/site_faces.parquet",
                     "site_neighbours_parquet": "data/processed/site_neighbours.parquet"}}
    (out / "config.yaml").write_text(yaml.safe_dump(cfg))
    return out / "config.yaml"


if __name__ == "__main__":
    import sys
    print(make_fixture(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 40))
