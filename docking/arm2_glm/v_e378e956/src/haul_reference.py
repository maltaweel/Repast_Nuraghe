#!/usr/bin/env python3
"""Reference-faithful haul route search and re-pricing (the lead's spec, 2026-11-04).

Reverse Dijkstra from the site over the directed mu 0.3 graph:
- binary heap of (cost, cell), cell = row*W+col: equal costs pop ascending cell index;
- neighbours scanned in band order N, NE, E, SE, S, SW, W, NW: the neighbour via band k
  of cell x is u = x - m_k, with move cost = band_k[u] (the cost of moving u -> x);
- a cell's parent is replaced only on a strictly lower cost (float32 accumulation);
- search stops when an outcrop cell of the site's stone class is popped (the cheapest
  face); safety cap kbest_max_settle.

The route is the parent chain from the winning face to the site; re-pricing sums the
same moves' integer costs from the REFERENCE mu 0.38 / mu 0.1 rasters
(data/inputs/costsurface_mu/, uint16), each edge's cost read at its quarry-side cell.

Output: data/used/haul_tables.csv (one row per routed site).
"""
from __future__ import annotations

import heapq
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import yaml
from rasterio.features import rasterize

ROOT = Path(__file__).resolve().parent.parent
S32 = np.float32
ND = S32(-9999.0)
# documented band order: movement vector m_k for band k (band 1 = N = row-1)
M = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]
SQRT2 = S32(np.sqrt(S32(2.0)))


def outcrop_grid(lith, dc) -> tuple[np.ndarray, dict[str, int]]:
    classes = sorted(lith.loc[lith["BUILDSTONE"] == 1, "STONE"].unique())
    codes = {c: i + 1 for i, c in enumerate(classes)}
    shapes = [(geom, codes[st]) for st, geom in zip(lith["STONE"], lith.geometry) if st in codes]
    grid = rasterize(shapes, out_shape=(dc.height, dc.width), transform=dc.transform,
                     fill=255, dtype="uint8")
    return grid, codes


def main():
    only = set(sys.argv[1].split(',')) if len(sys.argv) > 1 else None
    src_file = os.environ.get("NURAGHE_SRC_FILE", "data/used/sourcing.csv")
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    sites = gpd.read_file(ROOT / cfg["data"]["sources"]["sites"]["file"])
    src = pd.read_csv((ROOT / src_file).resolve(), keep_default_na=False)
    lith = gpd.read_file((ROOT / cfg["data"]["sources"]["lithology"]["file"]).resolve())

    with rasterio.open((ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()) as dc:
        mu03 = dc.read()
        transform, H, W = dc.transform, dc.height, dc.width
        grid, codes = outcrop_grid(lith, dc)
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu038_25832_int.tif").resolve()) as r:
        mu38 = r.read()
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu01_25832_int.tif").resolve()) as r:
        mu01 = r.read()

    land2 = (mu03 > 0).any(axis=0)

    from rasterio.transform import rowcol
    class_code = {c: codes.get(c, 255) for c in src["stone_class"].unique()}

    rows = []
    n_unreachable = 0
    for i, (_, srow) in enumerate(src.iterrows()):
        uid = srow["uid"]
        if only is not None and uid not in only:
            continue
        cls = srow["stone_class"]
        if cls == "local_quarry":
            rows.append(dict(uid=uid, qx=None, qy=None, C30=0.0, C38=0.0, C01=0.0,
                             L_real_m=0.0, winner_face_cell=-1))
            continue
        g = sites[sites["uid"] == uid].iloc[0]
        r0, c0 = rowcol(transform, g.geometry.x, g.geometry.y)
        if not (0 <= r0 < H and 0 <= c0 < W) or not land2[r0, c0]:
            n_unreachable += 1
            rows.append(dict(uid=uid, qx=None, qy=None, C30=0.0, C38=0.0, C01=0.0,
                             L_real_m=0.0, winner_face_cell=-1))
            continue
        code = class_code.get(cls, 255)
        dist = {r0 * W + c0: S32(0.0)}
        parent = {}
        heap = [(0.0, r0 * W + c0)]
        settled_cap = 3000000
        popped = 0
        winner = None
        while heap:
            d, x = heapq.heappop(heap)
            popped += 1
            if popped > settled_cap:
                break
            if dist.get(x, np.inf) < d:
                continue  # stale entry
            xr, xc = divmod(x, W)
            if grid[xr, xc] == code:
                winner = x   # first popped outcrop cell of the class = cheapest face
                break
            # relax predecessors: u = x - m_k, cost = mu03[k][u]
            for k, (mdr, mdc) in enumerate(M):
                ur = xr - mdr
                uc = xc - mdc
                if not (0 <= ur < H and 0 <= uc < W):
                    continue
                w = mu03[k, ur, uc]
                if w == 0:
                    continue
                if not land2[ur, uc]:
                    continue
                u = ur * W + uc
                cand = S32(d + S32(w))
                if cand < dist.get(u, S32(np.inf)):
                    dist[u] = cand
                    parent[u] = x
                    heapq.heappush(heap, (float(cand), u))
        if winner is None:
            n_unreachable += 1
            rows.append(dict(uid=uid, qx=None, qy=None, C30=0.0, C38=0.0, C01=0.0,
                             L_real_m=0.0, winner_face_cell=-1))
            continue
        # route: winner -> site via parent
        path = [winner]
        x = winner
        while x != r0 * W + c0:
            x = parent[x]
            path.append(x)
        cells = np.array(path, dtype=np.int64)
        rr = cells // W
        cc = cells % W
        ur = rr[:-1]; uc = cc[:-1]
        vr = rr[1:]; vc = cc[1:]
        dr = vr - ur
        dc_ = vc - uc
        dstep = np.where((np.abs(dr) + np.abs(dc_)) == 2, S32(30.0) * SQRT2, S32(30.0))
        L = float(dstep.sum())
        dir_index = {m_: i for i, m_ in enumerate(M)}
        kk = np.array([dir_index[(int(a), int(b))] for a, b in zip(dr, dc_)], dtype=np.int64)
        ucells = (ur * W + uc).astype(np.int64)
        kk = kk.astype(np.int64) if kk.size else kk.astype(np.int64)
        C38 = float(mu38[kk, ur, uc].sum()) if kk.size else 0.0
        C01 = float(mu01[kk, ur, uc].sum()) if kk.size else 0.0
        C30 = float(dist[winner])
        qx, qy = transform * (int(cc[0]) + 0.5, int(rr[0]) + 0.5)
        rows.append(dict(uid=uid, qx=round(qx, 1), qy=round(qy, 1), C30=C30, C38=C38,
                         C01=C01, L_real_m=round(L, 1), winner_face_cell=int(winner)))
        if (i + 1) % 500 == 0:
            print(f"  {i + 1}/{len(src)}", flush=True)

    out = pd.DataFrame(rows)
    out_file = os.environ.get("NURAGHE_HAUL_OUT", "data/used/haul_tables.csv")
    out_path = Path(out_file)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out.to_csv(out_path, index=False)
    print(f"haul_tables: {len(out)} rows, unreachable {n_unreachable}")
    print(out[["C30", "C38", "C01", "L_real_m"]].describe().round(1).to_string())


if __name__ == "__main__":
    main()
