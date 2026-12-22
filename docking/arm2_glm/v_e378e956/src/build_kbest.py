#!/usr/bin/env python3
"""k-best quarry faces per site (k_quarries=5): extends the PASSED haul_reference search.

Same per-site reverse Dijkstra over the directed mu 0.3 graph: predecessors scanned in
band order N..NW, parent kept on strict improvement, float32 accumulation, cap 3M
settles. Face 0 = the passed winner. Implementation:
- every move cost is an INTEGER flatm and face-ordering costs are < 2^24, where float32
  addition of integers is exact; the heap packs (cost << 26 | cell) into one int64 whose
  ordering equals the passed float32 tuple ordering bit for bit (assert guards the bound).
- the search loop is a numba kernel (cache-compiled): identical pop order at ~50x the
  python pop rate; dist/parent/heap arrays preallocated once and reused per site.
- continues past face 0 until the first-popped cell of 5 DISTINCT outcrop regions has
  been collected: regions are the 8-connected components of EACH stone class separately
  (a face never spans two classes), over every outcrop cell whose class is in the site's
  stone set (site_stone_sets.csv) — the reference definition (the lead's five-face check,
  D-031b). Region ids are composite (class code x 10^7 + component label).
Routes re-priced on the reference mu 0.38 / mu 0.1 rasters at the quarry-side cell; per
face the path cells AND per-move costs (moves03/moves01 uint16) are stored for the track
rule (SCENARIOS.md 4.3).

Env: NURAGHE_SRC_FILE, NURAGHE_KBEST_OUT, NURAGHE_KBEST_PATHS, NURAGHE_ONLY,
NURAGHE_CLASS, NURAGHE_KBEST_REPORT.
Output CSV: uid, k, region, face_cell, C30, C38, C01, L_real_m, qx, qy, path_len.
npz: "paths::<uid>" int32 cells, "moves03::<uid>"/"moves01::<uid>" uint16 move costs,
"offs::<uid>" per-face offsets.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import numba as nb
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import yaml
from rasterio.features import rasterize
from rasterio.transform import rowcol
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent
M = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]
SQRT2 = np.float32(np.sqrt(np.float32(2.0)))
K_FACES = 5
SETTLE_CAP = 3_000_000
EXACT_BOUND = 1 << 24
CELL_BITS = 26
BIG = np.int64(1) << 32
HEAP_CAP = 48_000_000          # int64 slots (384 MB), reused across sites
STRUCT8 = np.ones((3, 3), dtype=int)
_M_DR = (-1, -1, 0, 1, 1, 1, 0, -1)   # band k movement rows: N, NE, E, SE, S, SW, W, NW
_M_DC = (0, 1, 1, 1, 0, -1, -1, -1)   # band k movement cols


def outcrop_grid(lith, dc):
    classes = sorted(lith.loc[lith["BUILDSTONE"] == 1, "STONE"].unique())
    codes = {c: i + 1 for i, c in enumerate(classes)}
    shapes = [(geom, codes[st]) for st, geom in zip(lith["STONE"], lith.geometry) if st in codes]
    grid = rasterize(shapes, out_shape=(dc.height, dc.width), transform=dc.transform,
                     fill=255, dtype="uint8")
    return grid, codes


@nb.njit(cache=True)
def _search(start, codes, H, W, bands, land, grid, regrid, dist, parent, heap, cap,
            kf, freg, fcell, sr0, sc0, far2):
    """The passed per-site reverse Dijkstra, band-order predecessors, strict-improvement
    parents, packed-int heap (identical ordering to the python reference). Collects the
    first-popped cell of up to kf distinct regions. far2 > 0 switches to the complexfar
    rule (SCENARIOS 19.6): accept the first settled stone-set cell at >= sqrt(far2)
    cells straight-line from (sr0, sc0). Returns (n_faces, pops)."""
    for i in range(dist.shape[0]):
        dist[i] = BIG
    dist[start] = 0
    hsize = 1
    heap[0] = start                      # cost 0: entry == cell
    pops = 0
    nfaces = 0
    while hsize > 0 and nfaces < kf and pops < cap:
        # pop: heap[0], move last to root, sift down (min-heap on packed int64)
        entry = heap[0]
        hsize -= 1
        if hsize > 0:
            heap[0] = heap[hsize]
            j = 0
            while True:
                l = 2 * j + 1
                r = l + 1
                m = j
                if l < hsize and heap[l] < heap[m]:
                    m = l
                if r < hsize and heap[r] < heap[m]:
                    m = r
                if m == j:
                    break
                t = heap[j]
                heap[j] = heap[m]
                heap[m] = t
                j = m
        cost = entry >> CELL_BITS
        x = entry & ((1 << CELL_BITS) - 1)
        if dist[x] < cost:
            continue  # stale entry: not a settle, must not count against the cap
        pops += 1
        xr = x // W
        xc = x - xr * W
        c = grid[x]
        in_set = False
        for ci in range(codes.shape[0]):
            if codes[ci] == c:
                in_set = True
                break
        if in_set:
            rl = regrid[x]
            if far2 > 0:
                ddr = xr - sr0
                ddc = xc - sc0
                accepted = (ddr * ddr + ddc * ddc) >= far2
            else:
                dup = False
                for f in range(nfaces):
                    if freg[f] == rl:
                        dup = True
                        break
                accepted = not dup
            if accepted:
                freg[nfaces] = rl
                fcell[nfaces] = x
                nfaces += 1
                if nfaces >= kf:
                    break
        # neighbours in band order N..NW; the predecessor of x via band k is
        # u = x - m_k and the move cost is band_k[u] read at the quarry-side cell
        # (identical to the passed haul_reference relaxation)
        xr = x // W
        xc = x - xr * W
        for k in range(8):
            ur = xr - _M_DR[k]
            uc = xc - _M_DC[k]
            if ur < 0 or ur >= H or uc < 0 or uc >= W:
                continue
            u = ur * W + uc
            if not land[u]:
                continue
            w = bands[k, u]
            if w > 0 and cost + w < dist[u]:
                dist[u] = cost + w
                parent[u] = x
                if hsize < heap.shape[0]:
                    heap[hsize] = ((cost + w) << CELL_BITS) | u
                    j = hsize
                    hsize += 1
                    while j > 0:
                        pp = (j - 1) >> 1
                        if heap[pp] <= heap[j]:
                            break
                        tv = heap[pp]
                        heap[pp] = heap[j]
                        heap[j] = tv
                        j = pp
    return nfaces, pops


def face_route(parent: np.ndarray, cell: int, start: int) -> np.ndarray:
    path = [cell]
    x = cell
    while x != start:
        x = int(parent[x])
        path.append(x)
    return np.array(path, dtype=np.int64)


def reprice(cells: np.ndarray, W: int, mu03, mu38, mu01):
    """(C38, C01, L, m03, m01); edge costs read at the quarry-side cell (passed rule)."""
    rr, cc = cells // W, cells % W
    ur, uc = rr[:-1], cc[:-1]
    vr, vc = rr[1:], cc[1:]
    if not len(ur):
        return 0.0, 0.0, 0.0, np.zeros(0, np.uint16), np.zeros(0, np.uint16)
    dr, dcl = vr - ur, vc - uc
    dstep = np.where((np.abs(dr) + np.abs(dcl)) == 2, np.float32(30.0) * SQRT2, np.float32(30.0))
    L = float(dstep.sum())
    dir_index = {m: i for i, m in enumerate(M)}
    kk = np.array([dir_index[(int(a), int(b))] for a, b in zip(dr, dcl)], dtype=np.int64)
    C38 = float(mu38[kk, ur, uc].sum())
    C01 = float(mu01[kk, ur, uc].sum())
    m03 = mu03[kk, ur, uc].astype(np.uint16)
    m01 = mu01[kk, ur, uc].astype(np.uint16)
    return C38, C01, L, m03, m01


def main():
    src_file = os.environ.get("NURAGHE_SRC_FILE", "data/used/sourcing.csv")
    only = set(os.environ["NURAGHE_ONLY"].split(",")) if os.environ.get("NURAGHE_ONLY") else None
    cls_filter = os.environ.get("NURAGHE_CLASS")
    kf = int(os.environ.get("NURAGHE_KFACES", str(K_FACES)))
    all_codes = os.environ.get("NURAGHE_CODES", "") == "ALL"   # buildstone variant: 19.6
    complexfar = os.environ.get("NURAGHE_COMPLEXFAR") == "1"   # >=3,000 m source: 19.6
    raster_override = os.environ.get("NURAGHE_RASTER")         # mu-variant tables
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    src = pd.read_csv((ROOT / src_file).resolve(), keep_default_na=False)
    if cls_filter:
        src = src[src["stone_class"] == cls_filter]
    if only:
        src = src[src["uid"].isin(only)]
    sites = gpd.read_file(ROOT / cfg["data"]["sources"]["sites"]["file"])
    site_xy = {u: (g.x, g.y) for u, g in zip(sites["uid"], sites.geometry)}
    sets_file = os.environ.get("NURAGHE_SETS_FILE",
                               "../data/inputs/stone/site_stone_sets.csv")
    sets_df = pd.read_csv((ROOT / sets_file).resolve())
    site_set = {u: frozenset(s.split(";")) for u, s in
                zip(sets_df["UID"], sets_df["stone_set"])}
    site_set = {u: frozenset(c.strip() for c in s) for u, s in site_set.items()}

    t0 = time.time()
    raster_p = Path(raster_override).resolve() if raster_override else \
        (ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()
    with rasterio.open(raster_p) as dc:
        mu03 = dc.read()
        transform, H, W = dc.transform, dc.height, dc.width
        grid, codes = outcrop_grid(gpd.read_file(
            (ROOT / cfg["data"]["sources"]["lithology"]["file"]).resolve()), dc)
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu038_25832_int.tif").resolve()) as r:
        mu38 = r.read()
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu01_25832_int.tif").resolve()) as r:
        mu01 = r.read()
    n_cells = H * W
    bands = np.ascontiguousarray(mu03.reshape(8, -1))
    land_flat = np.ascontiguousarray(((mu03 > 0).any(axis=0)).ravel())
    grid_flat = np.ascontiguousarray(grid.ravel())
    dist = np.empty(n_cells, dtype=np.int64)
    parent = np.empty(n_cells, dtype=np.int32)
    heap = np.empty(HEAP_CAP, dtype=np.int64)
    freg = np.zeros(kf, dtype=np.int64)
    fcell = np.zeros(kf, dtype=np.int64)
    print(f"loaded rasters in {time.time()-t0:.0f}s; compiling kernel...", flush=True)

    rows: list[dict] = []
    per_site: dict[str, dict] = {}
    # composite region grid: code x 10^7 + component label per class (D-031b)
    t_reg = time.time()
    regrid = np.full(H * W, -1, dtype=np.int64)
    for code in sorted(codes.values()):
        lab, nlab = ndimage.label(grid == code, structure=STRUCT8)
        mask = lab > 0
        regrid.ravel()[mask.ravel()] = code * 10_000_000 + lab.ravel()[mask.ravel()]
        del lab
    print(f"region grid ({len(codes)} classes, {int((regrid > 0).sum())} outcrop cells) "
          f"in {time.time()-t_reg:.0f}s", flush=True)
    settle_hist: list[int] = []

    def zero_entry(uid: str) -> dict:
        return dict(uid=uid, k=0, region=-1, face_cell=-1, C30=0.0, C38=0.0,
                    C01=0.0, L_real_m=0.0, qx=None, qy=None, path_len=0,
                    paths=np.zeros(0, dtype=np.int32),
                    m03=np.zeros(0, dtype=np.uint16), m01=np.zeros(0, dtype=np.uint16))

    t00 = time.time()
    for n_done, (_, srow) in enumerate(src.iterrows(), 1):
        uid, cls = srow["uid"], srow["stone_class"]
        if cls == "local_quarry":
            per_site[uid] = {"faces": [zero_entry(uid)]}
            continue
        x0, y0 = site_xy[uid]
        r0, c0 = rowcol(transform, x0, y0)
        if not (0 <= r0 < H and 0 <= c0 < W) or not land_flat[r0 * W + c0]:
            per_site[uid] = {"faces": [zero_entry(uid)]}
            continue
        code_list = sorted({codes[c] for c in site_set.get(uid, frozenset()) if c in codes})
        if not code_list:
            code_list = [codes.get(cls, 255)]
        if all_codes:
            code_list = sorted(codes.values())
        code_arr = np.array(code_list, dtype=np.uint8)
        start = r0 * W + c0
        far2 = 10_000 if complexfar else 0   # (3000 m / 30 m)^2
        nfaces, pops = _search(start, code_arr, H, W, bands, land_flat, grid_flat,
                               regrid, dist, parent, heap, SETTLE_CAP, kf, freg, fcell,
                               r0, c0, far2)
        settle_hist.append(int(pops))
        if nfaces == 0:
            per_site[uid] = {"faces": [zero_entry(uid)]}
            continue
        flist = []
        for fk in range(nfaces):
            cell = int(fcell[fk])
            C30 = int(dist[cell])
            assert C30 < EXACT_BOUND, f"{uid} face {fk}: C30 {C30} exceeds float32 exact range"
            cells = face_route(parent, cell, start)
            C38, C01, L, m03v, m01v = reprice(cells, W, mu03, mu38, mu01)
            qx, qy = transform * (int(cells[0] % W) + 0.5, int(cells[0] // W) + 0.5)
            flist.append(dict(uid=uid, k=fk, region=int(freg[fk]), face_cell=cell,
                              C30=float(C30), C38=C38, C01=C01, L_real_m=round(L, 1),
                              qx=round(qx, 1), qy=round(qy, 1), path_len=len(cells),
                              paths=cells.astype(np.int32), m03=m03v, m01=m01v))
        per_site[uid] = {"faces": flist}
        if n_done % 50 == 0:
            sh = np.array(settle_hist[-50:])
            print(f"  {n_done}/{len(src)}  settles p50={int(np.median(sh))} "
                  f"p90={int(np.percentile(sh, 90))} max={sh.max()}  "
                  f"elapsed {time.time()-t00:.0f}s", flush=True)

    out_rows = []
    kw: dict[str, np.ndarray] = {}
    for uid, rec in per_site.items():
        flist = rec["faces"]
        lens = [f["path_len"] for f in flist]
        kw[f"offs::{uid}"] = np.array([0] + list(np.cumsum(lens)), dtype=np.int64)
        kw[f"paths::{uid}"] = np.concatenate([f["paths"] for f in flist])
        kw[f"moves03::{uid}"] = np.concatenate([f["m03"] for f in flist])
        kw[f"moves01::{uid}"] = np.concatenate([f["m01"] for f in flist])
        for f in flist:
            d = {k: v for k, v in f.items() if k not in ("paths", "m03", "m01")}
            out_rows.append(d)
    out = pd.DataFrame(out_rows)
    out_file = Path(os.environ.get("NURAGHE_KBEST_OUT", "data/used/haul_kbest.csv"))
    if not out_file.is_absolute():
        out_file = ROOT / out_file
    out.to_csv(out_file, index=False)
    paths_file = Path(os.environ.get("NURAGHE_KBEST_PATHS", "data/used/haul_paths.npz"))
    if not paths_file.is_absolute():
        paths_file = ROOT / paths_file
    np.savez(paths_file, allow_pickle=False, **kw)
    sh = np.array(settle_hist) if settle_hist else np.array([0])
    print(f"kbest: {len(out)} face rows, {len(per_site)} sites in {time.time()-t00:.0f}s "
          f"-> {out_file.name}, {paths_file.name}", flush=True)
    if os.environ.get("NURAGHE_KBEST_REPORT") and len(sh):
        print("settles: p50 %d p90 %d p99 %d max %d" % (
            np.median(sh), np.percentile(sh, 90), np.percentile(sh, 99), sh.max()))


if __name__ == "__main__":
    main()
