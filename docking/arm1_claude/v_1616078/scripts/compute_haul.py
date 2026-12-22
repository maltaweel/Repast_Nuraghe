"""Least-cost land haul from the nearest allowed outcrop to each site (preprocessing only).

Follows data/inputs/stone/STONE_RULE.md and DECISION_LOG D014-D020. All paths and
parameters come from config.yaml at the project root.

Graph: directed 8-neighbour grid. Edge u -> v (direction k = 1..8: N, NE, E, SE, S, SW,
W, NW) costs band k of the drag-cost raster at u; band value 0 = impassable. Stone moves
outcrop -> site, so a multi-source Dijkstra is run from all outcrop cells of a class,
forward along the haul direction. Diagonal band values already include the sqrt(2)
distance factor (flat-terrain median 42 vs 30), so band values are used as is.

Determinism: integer costs; the heap key packs (cost, cell index) into one int64, so ties
are broken by the lowest cell index; classes are processed and combined in sorted order.

Usage: .venv/bin/python scripts/compute_haul.py [--config config.yaml]
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from numba import njit

# Direction k (1..8) -> (drow, dcol). Row index increases southwards.
DR = np.array([0, -1, -1, 0, 1, 1, 1, 0, -1], dtype=np.int64)
DC = np.array([0, 0, 1, 1, 1, 0, -1, -1, -1], dtype=np.int64)
STEP_LEN = np.array([0.0, 1.0, math.sqrt(2), 1.0, math.sqrt(2), 1.0, math.sqrt(2), 1.0, math.sqrt(2)])

INF = np.int64(2**62)
IDX_BITS = 27  # cell index must be < 2**27 (grid here: 43.7 M cells)
PRED_NONE = 0
PRED_SOURCE = 9


# --------------------------------------------------------------------------- core
@njit(cache=True)
def _heap_push(heap, n, key):
    if n == heap.shape[0]:
        new = np.empty(heap.shape[0] * 2, dtype=np.int64)
        new[:n] = heap[:n]
        heap = new
    i = n
    heap[i] = key
    while i > 0:
        p = (i - 1) >> 1
        if heap[p] <= key:
            break
        heap[i] = heap[p]
        i = p
    heap[i] = key
    return heap, n + 1


@njit(cache=True)
def _heap_pop(heap, n):
    top = heap[0]
    n -= 1
    if n > 0:
        last = heap[n]
        i = 0
        while True:
            c = 2 * i + 1
            if c >= n:
                break
            if c + 1 < n and heap[c + 1] < heap[c]:
                c += 1
            if heap[c] >= last:
                break
            heap[i] = heap[c]
            i = c
        heap[i] = last
    return top, n


@njit(cache=True)
def dijkstra_multi(cost, sources, dr, dc):
    """Multi-source Dijkstra on a directed 8-neighbour grid.

    cost: uint8 (8, H, W), cost[k-1, r, c] = cost of moving from (r, c) into its
          direction-k neighbour; 0 = impassable.
    sources: bool (H, W).
    Returns dist (int64, H*W; -1 = unreachable) and pred (uint8, H*W): direction k of
    the step that entered the cell (9 = source, 0 = not reached).
    """
    nb, H, W = cost.shape
    N = H * W
    mask = (np.int64(1) << IDX_BITS) - 1
    dist = np.full(N, INF, dtype=np.int64)
    pred = np.zeros(N, dtype=np.uint8)
    done = np.zeros(N, dtype=np.bool_)
    heap = np.empty(1 << 20, dtype=np.int64)
    n = 0
    flat_src = sources.ravel()
    for i in range(N):
        if flat_src[i]:
            dist[i] = 0
            pred[i] = PRED_SOURCE
            heap, n = _heap_push(heap, n, np.int64(i))
    while n > 0:
        key, n = _heap_pop(heap, n)
        u = key & mask
        if done[u]:
            continue
        done[u] = True
        du = key >> IDX_BITS
        r = u // W
        c = u - r * W
        for k in range(1, 9):
            w = cost[k - 1, r, c]
            if w == 0:
                continue
            rr = r + dr[k]
            cc = c + dc[k]
            if rr < 0 or rr >= H or cc < 0 or cc >= W:
                continue
            v = rr * W + cc
            nd = du + np.int64(w)
            if nd < dist[v]:
                dist[v] = nd
                pred[v] = k
                heap, n = _heap_push(heap, n, (nd << IDX_BITS) | v)
    for i in range(N):
        if dist[i] == INF:
            dist[i] = -1
    return dist, pred


@njit(cache=True)
def backtrack(pred, W, target, dr, dc, step_len):
    """Follow predecessors from target back to its source cell.

    Returns (source_index, path_length_in_cell_units, n_cells); (-1, nan, 0) if unreached.
    """
    if pred[target] == PRED_NONE:
        return -1, np.nan, 0
    u = target
    length = 0.0
    ncell = 1
    while pred[u] != PRED_SOURCE:
        k = pred[u]
        r = u // W
        c = u - r * W
        u = (r - dr[k]) * W + (c - dc[k])
        length += step_len[k]
        ncell += 1
    return u, length, ncell


# --------------------------------------------------------------------------- workers
_G: dict = {}


def _class_worker(cls: str):
    t0 = time.time()
    cost = _G["cost"]
    H, W = cost.shape[1:]
    dist, pred = dijkstra_multi(cost, _G["masks"][cls], DR, DC)
    cells = _G["site_cells"]
    m = len(cells)
    out_d = np.full(m, -1, dtype=np.int64)
    out_src = np.full(m, -1, dtype=np.int64)
    out_len = np.full(m, np.nan)
    out_n = np.zeros(m, dtype=np.int64)
    for i, t in enumerate(cells):
        if t < 0:
            continue
        out_d[i] = dist[t]
        s, ln, nc = backtrack(pred, W, t, DR, DC, STEP_LEN)
        out_src[i], out_len[i], out_n[i] = s, ln, nc
    reached = int((dist >= 0).sum())
    return cls, out_d, out_src, out_len, out_n, reached, time.time() - t0


# --------------------------------------------------------------------------- main
def snap_sites(xs, ys, transform, valid, max_cells):
    """Cell of each site; sites on an invalid cell are snapped to the nearest valid cell
    centre within max_cells * cell size (Euclidean), ties to lowest row-major index."""
    from rasterio.transform import rowcol

    H, W = valid.shape
    res = transform.a
    rows, cols = rowcol(transform, xs, ys)
    rows, cols = np.asarray(rows), np.asarray(cols)
    cell = np.full(len(xs), -1, dtype=np.int64)
    snapped = np.zeros(len(xs), dtype=bool)
    snap_d = np.zeros(len(xs))
    for i, (x, y, r, c) in enumerate(zip(xs, ys, rows, cols)):
        if 0 <= r < H and 0 <= c < W and valid[r, c]:
            cell[i] = r * W + c
            continue
        snapped[i] = True
        best = None
        for rr in range(max(r - max_cells, 0), min(r + max_cells + 1, H)):
            for cc in range(max(c - max_cells, 0), min(c + max_cells + 1, W)):
                if not valid[rr, cc]:
                    continue
                cx = transform.c + (cc + 0.5) * res
                cy = transform.f + (rr + 0.5) * transform.e
                d = math.hypot(cx - x, cy - y)
                if d <= max_cells * res and (best is None or d < best[0]):
                    best = (d, rr * W + cc)
        if best is None:
            snap_d[i] = np.nan
        else:
            snap_d[i], cell[i] = best
    return cell, snapped, snap_d


def main():
    import geopandas as gpd
    import pandas as pd
    import rasterio
    import yaml
    from rasterio.features import rasterize

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    args = ap.parse_args()
    root = Path(args.config).resolve().parent
    cfg = yaml.safe_load(open(args.config))
    P = {k: root / v for k, v in cfg["inputs"].items() if k not in ("sites_layer", "lithology_field")}
    par = cfg["parameters"]
    min_haul = float(par["min_haul_flatm"])
    t_start = time.time()

    # Inputs
    sites = gpd.read_file(P["sites_gpkg"], layer=cfg["inputs"]["sites_layer"])
    sets = pd.read_csv(P["stone_sets_csv"])
    assert len(sites) == 7167 and set(sites.UID) == set(sets.UID)
    sites = sites.merge(sets, on="UID", how="left", validate="1:1")
    site_classes = [sorted(s.split("; ")) for s in sites.stone_set]
    classes = sorted({c for cl in site_classes for c in cl})

    with rasterio.open(P["drag_cost_tif"]) as r:
        cost = r.read()
        transform, crs, shape = r.transform, r.crs, (r.height, r.width)
    with rasterio.open(P["dem_tif"]) as r:
        assert r.transform == transform and (r.height, r.width) == shape
        dem = r.read(1)
        dem_nodata = r.nodata
    assert cost.shape[1] * cost.shape[2] < 2**IDX_BITS
    valid = (cost > 0).any(axis=0)  # cell from which at least one move is possible
    H, W = shape

    # 1. Rasterise outcrops per class (cell-centre rule: all_touched=False)
    lith = gpd.read_file(P["lithology_shp"])
    assert lith.crs == crs or lith.crs.to_epsg() == 25832
    fld = cfg["inputs"]["lithology_field"]
    masks = {}
    for cls in classes:
        geoms = [g for g in lith.loc[lith[fld] == cls, "geometry"] if g is not None and not g.is_empty]
        masks[cls] = rasterize(((g, 1) for g in geoms), out_shape=shape, transform=transform,
                               fill=0, all_touched=False, dtype="uint8").astype(bool)
    t_raster = time.time() - t_start

    # 2. Snap
    xs, ys = sites.geometry.x.to_numpy(), sites.geometry.y.to_numpy()
    site_cell, snapped, snap_d = snap_sites(xs, ys, transform, valid, int(par["snap_max_cells"]))

    # 3. Dijkstra per class (parallel; arrays shared with forked workers copy-on-write)
    _G.update(cost=cost, masks=masks, site_cells=site_cell)
    dijkstra_multi(np.ones((8, 3, 3), np.uint8), np.eye(3, dtype=bool), DR, DC)  # JIT warm-up
    res = {}
    t0 = time.time()
    with get_context("fork").Pool(min(int(par["n_workers"]), len(classes), 16)) as pool:
        for out in pool.imap_unordered(_class_worker, classes):
            res[out[0]] = out[1:]
            print(f"  {out[0]:<18} reached {out[5]:>10,} cells  {out[6]:6.1f} s", flush=True)
    t_dij = time.time() - t0

    # 4/5. Per-site choice and attributes
    res_ = transform.a
    rows_out = []
    for i in range(len(sites)):
        best = None
        for cls in site_classes[i]:  # sorted -> ties go to first class alphabetically
            d = res[cls][0][i]
            if d >= 0 and (best is None or d < best[0]):
                best = (int(d), cls)
        rec = dict(UID=sites.UID.iat[i], haul_flatm=np.nan, haul_raw_flatm=np.nan, source_class="",
                   source_x=np.nan, source_y=np.nan, euclid_m=np.nan, path_len_m=np.nan,
                   n_cells=0, elev_site=np.nan, elev_src=np.nan, net_climb_m=np.nan,
                   snapped=bool(snapped[i]), snap_dist_m=round(float(snap_d[i]), 1) if snapped[i] else 0.0,
                   flag="", Q_SRC=sites.Q_SRC.iat[i])
        t = site_cell[i]
        if t < 0:
            # Not on the cost grid and no valid cell within the snap distance: no outcrop can
            # be reached over land, so rule 5 applies (local quarry at the minimum haul), but
            # it keeps its own flag so it is reported separately.
            rec.update(haul_flatm=min_haul, flag="unreachable")
            rows_out.append(rec)
            continue
        r, c = divmod(int(t), W)
        rec["elev_site"] = float(dem[r, c]) if dem[r, c] != dem_nodata else np.nan
        if best is None:
            rec.update(haul_flatm=min_haul, flag="local_quarry_assumed")
            rows_out.append(rec)
            continue
        d, cls = best
        _, src, plen, ncell = (x[i] for x in res[cls][:4])
        sr, sc = divmod(int(src), W)
        sx = transform.c + (sc + 0.5) * res_
        sy = transform.f + (sr + 0.5) * transform.e
        on_own = any(masks[k][r, c] for k in site_classes[i])
        if on_own:
            flag = "on_own_outcrop"
        elif d < min_haul:
            flag = "min_haul"
        else:
            flag = "ok"
        rec.update(haul_flatm=float(max(d, min_haul)) if flag != "on_own_outcrop" else min_haul,
                   haul_raw_flatm=float(d), source_class=cls, source_x=sx, source_y=sy,
                   euclid_m=round(math.hypot(sx - xs[i], sy - ys[i]), 1),
                   path_len_m=round(plen * res_, 1), n_cells=int(ncell),
                   elev_src=float(dem[sr, sc]), flag=flag)
        rec["net_climb_m"] = round(rec["elev_site"] - rec["elev_src"], 2)
        rows_out.append(rec)

    out = pd.DataFrame(rows_out)
    # Supervisor-audited per-site overrides (D024): applied after the computation, logged in the flag.
    for uid, ov in (cfg.get("haul_overrides") or {}).items():
        ov = dict(ov)
        ov.setdefault("haul_flatm", min_haul)  # OP085 ADD-2: on-outcrop overrides haul the minimum haul (parameter)
        m = out.UID == uid
        if m.sum() != 1:
            raise ValueError(f"haul override UID {uid} matches {int(m.sum())} rows")
        for k, v in ov.items():
            out.loc[m, k] = v
        out.loc[m, "flag"] = str(ov.get("flag", out.loc[m, "flag"].iat[0])) + "|override"
    out_path = root / cfg["outputs"]["site_haul_csv"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(out_path, index=False, float_format="%.2f")
    print(f"rasterise {t_raster:.1f} s, dijkstra (parallel) {t_dij:.1f} s, total {time.time() - t_start:.1f} s")
    print(out.flag.value_counts().to_string())
    print(f"wrote {out_path}")


if __name__ == "__main__":
    sys.exit(main())
