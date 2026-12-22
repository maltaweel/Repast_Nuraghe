"""OP085 B1 (D056): the mu 0.38 / 0.1 / 0.05 / 0.5 and buildstone_mu0.1 haul rows are a least-cost search ON each
raster (SCENARIOS.md 19.6 SC:855 "haul_flatm is the least drag cost ... from the cheapest allowed outcrop";
SC:864-867 "the same on those rasters" / "the same at mu 0.1"), not the mu-0.3 route re-priced (old B08).

Independent check: for sampled sites, a scipy Dijkstra on a raster window around the site that provably holds every
path cheaper than the old re-priced route (each move costs >= 15 flat-m, so a path of cost <= C_old stays within
C_old / 15 cells), with the allowed outcrop cells rasterised by cell centre (STONE_RULE rule 3). Before the fix
engine B used the re-priced cost, which is higher than the least cost at the sampled "changed" sites."""
import math

import numpy as np
import pandas as pd
import pytest

from engineb_helpers import ROOT, resolve
from model_b import haul

DR = np.array([-1, -1, 0, 1, 1, 1, 0, -1])  # bands 1..8 = N, NE, E, SE, S, SW, W, NW (data/inputs/extra/README.md 3)
DC = np.array([0, 1, 1, 1, 0, -1, -1, -1])
EXTRA = "data/inputs/extra/sardinia_drag_cost_8dir_mu0{}_25832_int.tif"
CASES = {  # haul value -> (mu, raster, stone set kind)
    "mu0.38": (0.38, "data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu038_25832_int.tif", "hybrid"),
    "mu0.1": (0.1, "data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu01_25832_int.tif", "hybrid"),
    "mu0.05": (0.05, EXTRA.format("05"), "hybrid"),
    "mu0.5": (0.5, EXTRA.format("5"), "hybrid"),
    "buildstone_mu0.1": (0.1, "data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu01_25832_int.tif", "buildstone"),
}


@pytest.fixture(scope="module")
def ctx():
    import geopandas as gpd
    from model_b.run import load_sites
    sites = load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})
    lith = gpd.read_file(ROOT / "data/inputs/geology/sardinia_lithology_25832.shp")
    sets = pd.read_csv(ROOT / "data/inputs/stone/site_stone_sets.csv").set_index("UID")["stone_set"]
    h = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID")
    f0 = pd.read_parquet(ROOT / "data/processed/site_faces.parquet").query("face_rank == 0").set_index("UID")
    return sites, lith, sets, h, f0


def old_cost(name, f0):
    """The superseded B08 rows (re-priced mu-0.3 route): face-table C038 / C01, and the legacy re-priced tables."""
    if name == "mu0.38":
        return f0["C038"].astype(float)
    if name == "mu0.1":
        return f0["C01"].astype(float)
    leg = {"mu0.05": "hybrid_mu005", "mu0.5": "hybrid_mu05", "buildstone_mu0.1": "buildstone_mu01"}[name]
    return pd.read_csv(ROOT / f"data/processed/engineb/haul_{leg}.csv").set_index("UID")["C"].astype(float)


def window_least_cost(raster, x, y, c_max, classes, lith):
    """Least drag cost from any allowed outcrop cell to the site's cell over a window holding all paths <= c_max."""
    import rasterio
    from rasterio.features import rasterize
    from rasterio.windows import Window
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra
    with rasterio.open(ROOT / raster) as r:
        row, col = r.index(x, y)
        rad = int(math.ceil(c_max / 15.0)) + 2
        r0, c0 = max(0, row - rad), max(0, col - rad)
        win = Window(c0, r0, min(r.width, col + rad + 1) - c0, min(r.height, row + rad + 1) - r0)
        cost = r.read(window=win).astype(np.int64)
        wt = r.window_transform(win)
    nb, H, W = cost.shape
    geoms = [g for g in lith.loc[lith["STONE"].isin(classes), "geometry"] if g is not None and not g.is_empty]
    allowed = rasterize(((g, 1) for g in geoms), out_shape=(H, W), transform=wt, fill=0, all_touched=False,
                        dtype="uint8").astype(bool)
    src, dst, w = [], [], []
    rr, cc = np.mgrid[0:H, 0:W]
    for k in range(8):  # forward drag move from cell x in direction k costs band k at x
        tr, tc = rr + DR[k], cc + DC[k]
        ok = (tr >= 0) & (tr < H) & (tc >= 0) & (tc < W) & (cost[k] > 0)
        src.append((rr * W + cc)[ok]); dst.append((tr * W + tc)[ok]); w.append(cost[k][ok])
    G = csr_matrix((np.concatenate(w).astype(float), (np.concatenate(src), np.concatenate(dst))), shape=(H * W,) * 2)
    site = (row - r0) * W + (col - c0)
    d = dijkstra(G.T, indices=site)  # reverse graph: from the site back to the outcrops
    tgt = d.reshape(H, W)[allowed]
    return float(tgt.min()), bool(allowed[row - r0, col - c0])


@pytest.mark.parametrize("name", list(CASES))
def test_rows_are_least_cost_on_their_raster(tmp_path, ctx, name):
    sites, lith, sets, h, f0 = ctx
    mu, raster, kind = CASES[name]
    s, _ = haul.site_specs(resolve(tmp_path, {"daybased.lit.mu": mu, "daybased.lit.haul": name},
                                   family="daybased_literature", name="b1")[0], sites)
    s = s.set_index("UID")
    old = old_cost(name, f0).reindex(s.index)
    ok = (~h["snapped"].reindex(s.index).astype(bool)) & ~h["flag"].reindex(s.index).astype(str).str.contains("override")
    changed = s.index[ok & (old > 300) & (old < 2000) & (s["C"] < old)]
    same = s.index[ok & (old > 300) & (old < 2000) & (s["C"] == old)]
    assert len(changed) >= 4  # the re-priced route is not the least-cost path at these sites
    pick = list(changed[:: max(1, len(changed) // 4)][:4]) + list(same[:: max(1, len(same) // 2)][:2])
    bs = sorted(lith.loc[lith["BUILDSTONE"] == 1, "STONE"].unique())
    xy = sites.set_index("UID")
    for uid in pick:
        cl = bs if kind == "buildstone" else sets[uid].split("; ")
        want, on = window_least_cost(raster, xy.at[uid, "x"], xy.at[uid, "y"], old[uid], cl, lith)
        assert s.at[uid, "C"] == want, (name, uid, s.at[uid, "C"], want, old[uid])
        assert bool(s.at[uid, "on_outcrop"]) == on
    # least cost never exceeds the re-priced route; the trip uses the row's own cost and length
    assert (s["C"] <= old + 1e-9).all()
    mh = 15.0  # ADD-2 (D057)
    trip = np.maximum(s["C"], mh) / 0.27 / 3600 + np.maximum(s["L"], mh) / 1.39 / 3600 + 0.25
    assert np.allclose(s["trip"], trip)


def test_lcp_tables_record_their_raster():
    import json
    from model_b.params import sha256_file
    for name, (mu, raster, kind) in CASES.items():
        meta = json.loads((ROOT / f"data/processed/engineb/haul_{haul.TABLE_FILES[name]}.json").read_text())
        assert meta["inputs"][raster] == sha256_file(ROOT / raster)
        assert haul.TABLE_FILES[name].startswith("lcp_")
