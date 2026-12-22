#!/usr/bin/env python3
"""Per-site sea transport option table (sea section of parameters_headline.yaml).

For every site eligible for sea (site AND its winning quarry face within coast_band_m
(2,000 m) of the coast, with a routed land face):
- landing B = the landing minimising the mu 0.38 drag cost from the SITE (reverse
  dijkstra on the land graph in a window around site+face, restricted to land cells
  within land_band_m (5,000 m) of the coast);
- landing A = the landing minimising the mu 0.38 drag cost from the FACE (forward
  dijkstra);
- sea_km = shortest water path between the two landings' blocks on the 90 m coastal
  water band.

Output columns per site: C1, L1 (face -> landing A), C2, L2 (landing B -> site),
sea_km, landing coordinates. The model composes per-block man-hours:
ceil(m/78.95) x land-leg times + ceil(m/100) x boat-leg time, and takes the min of
land-only vs sea per block.
"""
from __future__ import annotations

import heapq
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import yaml
from scipy import ndimage
from scipy.sparse import csr_matrix
import scipy.sparse.csgraph as csg

ROOT = Path(__file__).resolve().parents[1]
F = 3          # sea_grid_factor
STEP = F * 30.0


def window_graph(bands_mu, land_mask, coastal_mask, r0, c0, r1, c1):
    """CSR of the directed mu 0.38 land graph inside a window (documented band order)."""
    b = bands_mu[0, r0:r1, c0:c1]
    H, W = b.shape
    keep = land_mask[r0:r1, c0:c1] & coastal_mask[r0:r1, c0:c1]
    n = int(keep.sum())
    cell_to_node = np.full(H * W, -1, dtype=np.int32)
    cell_to_node[keep.ravel()] = np.arange(n, dtype=np.int32)
    DIRS = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]
    src_all, dst_all, w_all = [], [], []
    for k, (dr, dc) in enumerate(DIRS):
        frm = bands_mu[k, r0:r1, c0:c1]
        rr, cc = np.nonzero(frm > 0)
        rr = rr + r0 - r0
        vr = rr + dr
        vc = cc + dc
        ok = (vr >= 0) & (vr < H) & (vc >= 0) & (vc < W)
        vr = np.clip(vr, 0, H - 1)
        vc = np.clip(vc, 0, W - 1)
        ok &= keep[rr, cc] & keep[vr, vc]
        u = cell_to_node[rr * W + cc]
        v = cell_to_node[vr * W + vc]
        w = frm[rr, cc].astype(np.float32)
        m = ok & (u >= 0) & (v >= 0)
        src_all.append(u[m])
        dst_all.append(v[m])
        w_all.append(w[m])
    u = np.concatenate(src_all)
    v = np.concatenate(dst_all)
    w = np.concatenate(w_all)
    g = csr_matrix((w, (u, v)), shape=(n, n))
    g.sum_duplicates()
    return g, cell_to_node, keep, (r0, c0)


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    p = yaml.safe_load((ROOT / "../data/inputs/params/parameters_headline.yaml").read_text())
    sea_p = p["sea"]
    tr_p = p["transport"]
    sites = gpd.read_file(ROOT / cfg["data"]["sources"]["sites"]["file"])
    haul = pd.read_csv(ROOT / "data/used/haul_tables.csv")
    src = pd.read_csv(ROOT / "data/used/sourcing.csv", keep_default_na=False)

    with rasterio.open((ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()) as dc:
        mu03 = dc.read()
        transform = dc.transform
        H, W = dc.height, dc.width
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu038_25832_int.tif").resolve()) as r:
        mu38 = r.read()
    with rasterio.open((ROOT / cfg["data"]["sources"]["dem"]["file"]).resolve()) as r:
        dem = r.read(1)
        nodata = r.nodata if r.nodata is not None else -9999.0
    with rasterio.open((ROOT / cfg["data"]["sources"]["slope"]["file"]).resolve()) as r:
        slope = r.read(1)
    band = None

    sea_cell = (dem <= 0) | (dem == nodata)
    dist_coast = ndimage.distance_transform_edt(~sea_cell, sampling=(30.0, 30.0))
    land_mask = ~sea_cell
    coastal_mask = dist_coast <= sea_p["land_band_m"]

    # landings
    z_ok = (dem > 0) & (dem != nodata) & (dem <= sea_p["beach_max_z_m"])
    sl_ok = (slope <= sea_p["beach_max_slope_deg"]) & (slope != nodata) & (slope >= 0)
    landings = land_mask & z_ok & sl_ok & (dist_coast <= sea_p["attach_radius_blocks"] * 30.0)
    Hb, Wb = (dem.shape[0] // F, dem.shape[1] // F)
    sea_cell_b = sea_cell[: Hb * F, : Wb * F].reshape(Hb, F, Wb, F).mean(axis=(1, 3)) >= 0.5
    dist_land_b = ndimage.distance_transform_edt(sea_cell_b, sampling=(STEP, STEP))
    band = sea_cell_b & (dist_land_b <= sea_p["sea_band_m"])
    land_idx = np.flatnonzero(landings.ravel())
    print(f"landings: {len(land_idx):,} cells", flush=True)

    # coastal water band graph (90 m blocks, 8-connected), built once
    Hb, Wb = band.shape
    bw = band.ravel()
    n_b = int(bw.sum())
    b2n = np.full(Hb * Wb, -1, dtype=np.int32)
    b2n[bw] = np.arange(n_b, dtype=np.int32)
    src_all, dst_all, w_all = [], [], []
    br, bc = np.nonzero(band)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            vr = br + dr
            vc = bc + dc
            ok = (vr >= 0) & (vr < Hb) & (vc >= 0) & (vc < Wb)
            u = b2n[br * Wb + bc]
            v = b2n[np.clip(vr, 0, Hb - 1) * Wb + np.clip(vc, 0, Wb - 1)]
            m = ok & (u >= 0) & (v >= 0)
            src_all.append(u[m])
            dst_all.append(v[m])
            w_all.append(np.full(int(m.sum()), 90.0 * np.hypot(dr, dc), dtype=np.float32))
    band_g = csr_matrix(
        (np.concatenate(w_all), (np.concatenate(src_all), np.concatenate(dst_all))),
        shape=(n_b, n_b))

    from rasterio.transform import rowcol
    eligible = 0
    rows = []
    for _, h in haul.iterrows():
        uid = h["uid"]
        wf = h.get("winner_face_cell", -1)
        g = sites[sites["uid"] == uid].iloc[0]
        sr, sc = rowcol(transform, g.geometry.x, g.geometry.y)
        if not (0 <= sr < H and 0 <= sc < W):
            continue
        if wf is None or int(wf) < 0:
            continue
        if dist_coast[sr, sc] > sea_p["coast_band_m"]:
            continue
        fr, fc = divmod(int(wf), W)
        if dist_coast[fr, fc] > sea_p["coast_band_m"]:
            continue
        eligible += 1
        # window: 5 km box around site and face
        r0 = max(0, min(sr, fr) - 170)
        r1 = min(H, max(sr, fr) + 170)
        c0 = max(0, min(sc, fc) - 170)
        c1 = min(W, max(sc, fc) + 170)
        gwin, c2n, keep, origin = window_graph(mu38, land_mask, coastal_mask, r0, c0, r1, c1)
        Hw, Ww = r1 - r0, c1 - c0

        def cell_node(r, c):
            if r0 <= r < r1 and c0 <= c < c1:
                return int(c2n[(r - r0) * Ww + (c - c0)])
            return -1

        s_node = cell_node(sr, sc)
        f_node = cell_node(fr, fc)
        if s_node < 0 or f_node < 0:
            continue
        # leg 2 (landing -> site): reverse dijkstra = transposed graph from the site
        gt = gwin.T.tocsr()
        dist_s, pred_s = csg.dijkstra(gt, directed=True, indices=s_node,
                                      return_predecessors=True)
        # leg 1 (face -> landing): forward dijkstra from the face
        dist_f, pred_f = csg.dijkstra(gwin, directed=True, indices=f_node,
                                      return_predecessors=True)

        # landings in window, reachable from both
        win_land = land_idx[(land_idx // W >= r0) & (land_idx // W < r1)
                            & (land_idx % W >= c0) & (land_idx % W < c1)]
        best = None
        for cell in win_land:
            rr = cell // W
            cc = cell % W
            nb = cell_node(rr, cc)
            if nb < 0 or not np.isfinite(dist_s[nb]) or not np.isfinite(dist_f[nb]):
                continue
            c1_ = float(dist_f[nb])
            c2_ = float(dist_s[nb])
            if best is None or (c1_ + c2_) < best[0]:
                best = (c1_ + c2_, c1_, c2_, rr, cc, nb)
        if best is None:
            continue
        _, C1_cost, C2_cost, brr, bcc, bnode = best
        # leg 2 chain: landing -> site (pred on the transposed graph)
        chain2 = [bnode]
        x = bnode
        hops = 0
        while x != s_node and pred_s[x] != -9999 and hops < 100000:
            x = pred_s[x]
            chain2.append(x)
            hops += 1
        cells2 = [divmod(int(x), Ww) for x in chain2]
        L2 = 0.0
        for (a_r, a_c), (b_r, b_c) in zip(cells2, cells2[1:]):
            L2 += 30.0 * np.hypot(b_r - a_r, b_c - a_c)
        # leg 1 chain: face -> landing
        chain1 = [bnode]
        x = bnode
        hops = 0
        while x != f_node and pred_f[x] != -9999 and hops < 100000:
            x = pred_f[x]
            chain1.append(x)
            hops += 1
        cells1 = [divmod(int(x), Ww) for x in chain1]
        L1 = 0.0
        for (a_r, a_c), (b_r, b_c) in zip(cells1, cells1[1:]):
            L1 += 30.0 * np.hypot(b_r - a_r, b_c - a_c)
        # landing coordinates (window cells -> global)
        ax, ay = transform * (cells1[0][1] + c0 + 0.5, cells1[0][0] + r0 + 0.5)
        bx, by = transform * (cells2[0][1] + c0 + 0.5, cells2[0][0] + r0 + 0.5)
        # sea leg: shortest water path landing A block -> landing B block
        ab_r, ab_c = (cells1[0][0] + r0) // F, (cells1[0][1] + c0) // F
        bb_r, bb_c = (cells2[0][0] + r0) // F, (cells2[0][1] + c0) // F
        if not (band[ab_r, ab_c] and band[bb_r, bb_c]):
            continue
        a_id = int(b2n[ab_r * Wb + ab_c])
        b_id = int(b2n[bb_r * Wb + bb_c])
        sea_km = float(csg.dijkstra(band_g, directed=False, indices=a_id)[b_id])
        rows.append(dict(uid=uid, C1=round(C1_cost, 1), L1=round(L1, 1),
                         C2=round(C2_cost, 1), L2=round(L2, 1), sea_km=round(sea_km, 3),
                         landingA_x=round(ax, 1), landingA_y=round(ay, 1),
                         landingB_x=round(bx, 1), landingB_y=round(by, 1)))
        if len(rows) % 200 == 0:
            print(f"  {len(rows)} sea options", flush=True)

    out = pd.DataFrame(rows)
    out.to_csv(ROOT / "data/used/sea_options.csv", index=False)
    print(f"sea_options: {len(out)} rows for {eligible} eligible sites")


if __name__ == "__main__":
    main()
