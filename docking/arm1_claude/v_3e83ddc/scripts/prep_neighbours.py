"""Site neighbour pairs (INTERFACE.md A.3 -> data/processed/site_neighbours.parquet).

One row per unordered pair (UID_a < UID_b) with straight-line distance <= cooperation.R_m:
  dist_km      straight-line distance between the site points (km)
  walk_h       straight-line distance / return_walk_ms (h); no route-based walk is used
  sea_people_h people's sea journey (h): walk (straight line) site a -> landing, embark+disembark
               (people_embark_h), boat at sea_kn over the 90 m coastal water blocks (one way, no
               boat factor), walk landing -> site b. Minimised over landing pairs. Null unless both
               sites have a landing within people_walk_to_landing_m and the journey <= people_max_h.
Landings, water blocks and the land/sea mask are the same as for the sea faces (prep_faces.py).

Usage: .venv/bin/python scripts/prep_neighbours.py [--config config.yaml]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compute_haul import IDX_BITS, _heap_pop, _heap_push  # noqa: E402
from prep_common import DC, DR, load_config, load_params, p_in, p_out  # noqa: E402
from prep_faces import build_sea_graph  # noqa: E402


@njit(cache=True)
def block_dijkstra(src_b, src_t, blk_id, blk_r, blk_c, g, cell, ms_per_m, bound, dr, dc, dist, stamp, tag):
    """Multi-source Dijkstra (integer ms) on the water blocks; dist valid where stamp == 2*tag+2."""
    HB, WB = blk_id.shape
    mask = (np.int64(1) << IDX_BITS) - 1
    heap = np.empty(1 << 14, dtype=np.int64)
    n = 0
    reach = 2 * tag + 1
    done = 2 * tag + 2
    for j in range(src_b.shape[0]):
        b = src_b[j]
        t = src_t[j]
        if stamp[b] != reach or t < dist[b]:
            stamp[b] = reach
            dist[b] = t
            heap, n = _heap_push(heap, n, (t << IDX_BITS) | b)
    orth = g * cell * ms_per_m
    diag = g * cell * math.sqrt(2.0) * ms_per_m
    while n > 0:
        key, n = _heap_pop(heap, n)
        x = key & mask
        if stamp[x] == done:
            continue
        d = key >> IDX_BITS
        if d > bound:
            break
        stamp[x] = done
        R = blk_r[x]
        C = blk_c[x]
        for kk in range(1, 9):
            RR = R + dr[kk]
            CC = C + dc[kk]
            if RR < 0 or RR >= HB or CC < 0 or CC >= WB:
                continue
            y = blk_id[RR, CC]
            if y < 0 or stamp[y] == done:
                continue
            nd = d + np.int64(round(diag if (dr[kk] != 0 and dc[kk] != 0) else orth))
            if stamp[y] != reach or nd < dist[y]:
                stamp[y] = reach
                dist[y] = nd
                heap, n = _heap_push(heap, n, (nd << IDX_BITS) | y)


def site_access(xs, ys, land_xy, land_blk, land_att, walk_max, vw, boat_ms):
    """Per site: water blocks reachable via a landing within walk_max (straight line), with the
    least access time (walk + attach boat distance), in ms. Returns list of (blocks, times)."""
    from scipy.spatial import cKDTree

    tree = cKDTree(land_xy)
    out = []
    for x, y, nb in zip(xs, ys, tree.query_ball_point(np.c_[xs, ys], walk_max)):
        if not nb:
            out.append((np.zeros(0, np.int64), np.zeros(0, np.int64)))
            continue
        nb = np.array(sorted(nb))
        t = np.hypot(land_xy[nb, 0] - x, land_xy[nb, 1] - y) / vw * 1000.0 + land_att[nb] * boat_ms
        b = land_blk[nb].astype(np.int64)
        o = np.lexsort((t, b))
        b, t = b[o], t[o]
        first = np.r_[True, b[1:] != b[:-1]]
        out.append((b[first], np.rint(t[first]).astype(np.int64)))
    return out


def main():
    import geopandas as gpd
    import pandas as pd
    import rasterio
    from scipy.spatial import cKDTree

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    args = ap.parse_args()
    root, cfg = load_config(args.config)
    prm = load_params(root, cfg)
    sp, tp, cp = prm["sea"], prm["transport"], prm["cooperation"]
    t0 = time.time()
    sites = gpd.read_file(p_in(root, cfg, "sites_gpkg"), layer=cfg["inputs"]["sites_layer"])
    uids = sites.UID.to_numpy()
    xs, ys = sites.geometry.x.to_numpy(), sites.geometry.y.to_numpy()
    with rasterio.open(p_in(root, cfg, "drag_cost_tif")) as r:
        valid = (r.read() > 0).any(axis=0)
        T = r.transform
    with rasterio.open(p_in(root, cfg, "dem_tif")) as r:
        dem, nodata = r.read(1), r.nodata
    with rasterio.open(p_in(root, cfg, "slope_tif")) as r:
        slope = r.read(1)
    S = build_sea_graph(dem, nodata, slope, valid, T.a, sp)
    del dem, slope, valid

    vw = float(tp["return_walk_ms"])
    boat_ms = 1000.0 / (float(sp["sea_kn"]) * float(sp["knot_ms"]))   # people: one way, no boat factor
    embark_ms = float(sp["people_embark_h"]) * 3.6e6
    max_ms = float(sp["people_max_h"]) * 3.6e6
    lid = np.nonzero(S["land_blk"] >= 0)[0]
    cells = S["dom_cell"][lid]
    lr, lc = np.divmod(cells, S["dom_id"].shape[1])
    land_xy = np.c_[T.c + (lc + 0.5) * T.a, T.f + (lr + 0.5) * T.e]
    acc = site_access(xs, ys, land_xy, S["land_blk"][lid], S["land_att"][lid],
                      float(sp["people_walk_to_landing_m"]), vw, boat_ms)
    has = np.array([a[0].size > 0 for a in acc])

    # Pairs within R_m (straight line), stored with UID_a < UID_b.
    pairs = cKDTree(np.c_[xs, ys]).query_pairs(float(cp["R_m"]), output_type="ndarray")
    a, b = pairs[:, 0], pairs[:, 1]
    sw = uids[a] > uids[b]
    a[sw], b[sw] = b[sw].copy(), a[sw].copy()
    o = np.lexsort((uids[b], uids[a]))
    a, b = a[o], b[o]
    dist_m = np.hypot(xs[a] - xs[b], ys[a] - ys[b])
    sea_h = np.full(a.size, np.nan)

    nS = S["n_blocks"]
    dist = np.zeros(nS, np.int64)
    stamp = np.zeros(nS, np.int32)
    bound = np.int64(max_ms)
    cand = np.nonzero(has[a] & has[b])[0]
    by_a = pd.Series(cand).groupby(a[cand]).apply(list).to_dict() if cand.size else {}
    for tag, ia in enumerate(sorted(by_a)):
        sb, st = acc[ia]
        block_dijkstra(sb, st, S["blk_id"], S["blk_r"], S["blk_c"], S["g"], T.a, boat_ms, bound, DR, DC,
                       dist, stamp, tag)
        done = 2 * tag + 2
        for p in by_a[ia]:
            bb, bt = acc[b[p]]
            ok = stamp[bb] == done
            if ok.any():
                tot = (dist[bb[ok]] + bt[ok]).min() + embark_ms
                if tot <= max_ms:
                    sea_h[p] = tot / 3.6e6
    df = pd.DataFrame(dict(UID_a=uids[a], UID_b=uids[b], dist_km=dist_m / 1000.0, walk_h=dist_m / vw / 3600.0,
                           sea_people_h=sea_h))
    out = p_out(root, cfg, "site_neighbours_parquet")
    df.to_parquet(out, index=False)
    q = [0, 0.1, 0.5, 0.9, 1]
    stats = dict(n_pairs=int(len(df)), n_sites_with_landing=int(has.sum()), n_pairs_both_landing=int(cand.size),
                 n_pairs_sea=int(np.isfinite(sea_h).sum()),
                 n_pairs_sea_faster_than_walk=int((df.sea_people_h < df.walk_h).sum()),
                 neighbours_per_site={str(k): float(v) for k, v in
                                      pd.Series(np.r_[a, b]).value_counts().reindex(range(len(uids)), fill_value=0)
                                      .quantile(q).items()},
                 isolated_sites=int((pd.Series(np.r_[a, b]).value_counts().reindex(range(len(uids)), fill_value=0) == 0).sum()),
                 sea_people_h_quantiles={str(k): float(v) for k, v in df.sea_people_h.dropna().quantile(q).items()},
                 runtime_s=round(time.time() - t0, 1))
    json.dump(stats, open(p_out(root, cfg, "site_neighbours_stats_json"), "w"), indent=1)
    print(json.dumps(stats, indent=1))
    print(f"wrote {out}")


if __name__ == "__main__":
    sys.exit(main())
