"""Route moves of the land faces of the tower-formula base (SCENARIOS.md 3.3 relay legs at mu 0.3; 4.3 tracks).

Wave 2 (D044, MODEL_CHOICES C40). The face table (site_faces.parquet) stores per land face only route totals
(C03, C01, L_m) and relay legs priced at the site's mu (0.38 or 0.1). The tower-formula base needs
  - the relay legs priced at mu 0.3 (section 3.3: "Relay leg: C/drag/3600 + L/walk/3600 + load_unload_h/2"
    with C on the mu 0.3 raster), and
  - the route cells with their move length, mu 0.3 cost c03 and mu 0.1 cost c01 (section 4.3, tracks).
This script re-traces the routes of the faces already in the table; it never changes the face set.

For each site: a reverse Dijkstra on the mu 0.3 raster from the site cell (snapped exactly as prep_faces.py),
with exactly the relaxation order of prep_faces.land_search (same heap, unique keys dist<<IDX_BITS|cell, so the
pop sequence and the shortest-path tree are the same), run until every target cell is settled. Targets: the
src cell (src_x, src_y = the face's first settled cell) of each land face with face_rank < k_quarries. Each
route is backtracked face cell -> site; a move is stored at its departing cell.

Checks (every route): sum c03 == C03, sum c01 == C01, |length - L_m| < 1e-6 m; failures abort.

Output (next to the face table): site_routes.npz (cell int32, dir uint8, c03 uint16, c01 uint16, len float64
per move; route_ptr int64) and site_routes_index.parquet (UID, face_id, face_rank, ptr0, n_moves, C03, C01,
L_m), plus site_routes.json (face table sha256, counts). The model refuses a routes file built from another
face table.

Usage: .venv/bin/python scripts/prep_routes.py [--config config.yaml] [--faces PATH] [--workers 4]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compute_haul import IDX_BITS, _heap_pop, _heap_push, snap_sites  # noqa: E402
from prep_common import DC, DR, load_config, load_params, p_in, p_out, step_lengths  # noqa: E402


@njit(cache=True)
def search_targets(site, c03, dr, dc, dist, stamp, pred, tag, targets, cap):
    """prep_faces.land_search's Dijkstra (same relaxation order), stopped once every target cell is settled."""
    nb, H, W = c03.shape
    mask = (np.int64(1) << IDX_BITS) - 1
    heap = np.empty(1 << 16, dtype=np.int64)
    n = 0
    reach = 2 * tag + 1
    done = 2 * tag + 2
    dist[site] = 0
    stamp[site] = reach
    pred[site] = 0
    heap, n = _heap_push(heap, n, np.int64(site))
    nt = targets.shape[0]
    found = np.zeros(nt, dtype=np.bool_)
    left = nt
    settled = 0
    while n > 0:
        key, n = _heap_pop(heap, n)
        u = key & mask
        if stamp[u] == done:
            continue
        du = key >> IDX_BITS
        stamp[u] = done
        settled += 1
        for t in range(nt):
            if not found[t] and targets[t] == u:
                found[t] = True
                left -= 1
        if left == 0 or settled > cap:
            break
        r = u // W
        c = u - r * W
        for kk in range(1, 9):
            rr = r - dr[kk]
            cc = c - dc[kk]
            if rr < 0 or rr >= H or cc < 0 or cc >= W:
                continue
            w = c03[kk - 1, rr, cc]
            if w == 0:
                continue
            v = rr * W + cc
            nd = du + np.int64(w)
            sv = stamp[v]
            if sv == done:
                continue
            if sv != reach or nd < dist[v]:
                stamp[v] = reach
                dist[v] = nd
                pred[v] = kk
                heap, n = _heap_push(heap, n, (nd << IDX_BITS) | v)
    return left, settled


@njit(cache=True)
def backtrack(start, site, pred, c03, c01, slen, dr, dc, cell_o, dir_o, a_o, b_o, len_o):
    nb, H, W = c03.shape
    v = start
    m = 0
    while v != site:
        kk = pred[v]
        vr = v // W
        vc = v - vr * W
        cell_o[m] = v
        dir_o[m] = kk
        a_o[m] = c03[kk - 1, vr, vc]
        b_o[m] = c01[kk - 1, vr, vc]
        len_o[m] = slen[kk]
        m += 1
        v = (vr + dr[kk]) * W + vc + dc[kk]
    return m


_G, _W = {}, {}
MAXM = 1 << 20


def _arrays():
    if "dist" not in _W:
        N = _G["H"] * _G["W"]
        _W["dist"] = np.zeros(N, dtype=np.int64)
        _W["stamp"] = np.zeros(N, dtype=np.int32)
        _W["pred"] = np.zeros(N, dtype=np.uint8)
        _W["out"] = (np.zeros(MAXM, np.int64), np.zeros(MAXM, np.int64), np.zeros(MAXM, np.int64),
                     np.zeros(MAXM, np.int64), np.zeros(MAXM))
    return _W


def route_site(i):
    G = _G
    w = _arrays()
    s = int(G["site_cell"][i])
    faces = G["targets"][i]  # [(face_id, face_rank, cell, C03, C01, L)]
    tg = np.array([f[2] for f in faces], dtype=np.int64)
    left, settled = search_targets(s, G["c03"], DR, DC, w["dist"], w["stamp"], w["pred"], i, tg, G["cap"])
    if left:
        raise RuntimeError(f"site {G['uids'][i]}: {left} target face cells not settled (cap {G['cap']})")
    out = []
    for fid, rk, cell, C03, C01, L in faces:
        m = backtrack(cell, s, w["pred"], G["c03"], G["c01"], G["slen"], DR, DC, *w["out"])
        cl, dr_, a, b, ln = (x[:m].copy() for x in w["out"])
        if int(a.sum()) != C03 or int(b.sum()) != C01 or abs(float(ln.sum()) - L) > 1e-6:
            raise RuntimeError(f"site {G['uids'][i]} face {fid}: route sums {a.sum()}, {b.sum()}, {ln.sum()} "
                               f"!= table {C03}, {C01}, {L}")
        out.append((fid, rk, C03, C01, L, cl.astype(np.int32), dr_.astype(np.uint8), a.astype(np.uint16),
                    b.astype(np.uint16), ln))
    return i, out, int(settled)


def main():
    import geopandas as gpd
    import pandas as pd
    import rasterio

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--faces", help="face table (default: the config's model.site_faces_parquet)")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    root, cfg = load_config(args.config)
    prm = load_params(root, cfg)
    k = int(prm["transport"]["k_quarries"])
    faces_path = Path(args.faces) if args.faces else root / cfg["model"]["site_faces_parquet"]
    sha = hashlib.sha256(faces_path.read_bytes()).hexdigest()
    t0 = time.time()
    sites = gpd.read_file(p_in(root, cfg, "sites_gpkg"), layer=cfg["inputs"]["sites_layer"])
    uids = sites.UID.astype(str).tolist()
    with rasterio.open(p_in(root, cfg, "drag_cost_tif")) as r:
        c03 = r.read()
        transform = r.transform
        H, W = r.height, r.width
    with rasterio.open(p_out(root, cfg, "cost_mu01_tif")) as r:
        c01 = r.read()
        assert r.transform == transform
    valid = (c03 > 0).any(axis=0)
    slen = step_lengths(transform.a)
    xs, ys = sites.geometry.x.to_numpy(), sites.geometry.y.to_numpy()
    site_cell, _snapped, _d = snap_sites(xs, ys, transform, valid, int(prm["stone"]["nodata_snap_radius_cells"]))
    del valid
    f = pd.read_parquet(faces_path)
    land = f[(f["mode"] == "land") & (f["face_rank"] < k)].sort_values(["UID", "face_rank"])
    col = ((land["src_x"] - transform.c) / transform.a - 0.5).round().astype(np.int64)
    row = ((land["src_y"] - transform.f) / transform.e - 0.5).round().astype(np.int64)
    land = land.assign(cell=row * W + col)
    idx_of = {u: i for i, u in enumerate(uids)}
    targets = {}
    for rec in land[["UID", "face_id", "face_rank", "cell", "C03", "C01", "L_m"]].itertuples(index=False):
        if int(rec.C03) <= 0:
            continue  # on the outcrop (or local quarry): no route moves
        targets.setdefault(idx_of[rec.UID], []).append(
            (int(rec.face_id), int(rec.face_rank), int(rec.cell), int(rec.C03), int(rec.C01), float(rec.L_m)))
    todo = sorted(targets)
    _G.update(c03=c03, c01=c01, slen=slen, site_cell=site_cell, targets=targets, uids=uids, H=H, W=W,
              cap=int(prm["transport"]["kbest_max_settle"]))
    if todo:
        route_site(todo[0])  # JIT warm-up in the parent
        _W.clear()
    res = {}
    with ProcessPoolExecutor(args.workers, mp_context=get_context("fork")) as pool:
        for n_done, (i, out, _st) in enumerate(pool.map(route_site, todo, chunksize=8), 1):
            res[i] = out
            if n_done % 1000 == 0:
                print(f"  routes {n_done}/{len(todo)} {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
    idx_rows, parts = [], []
    ptr = 0
    for i in todo:
        for fid, rk, C03, C01, L, cl, dr_, a, b, ln in res[i]:
            idx_rows.append(dict(UID=uids[i], face_id=fid, face_rank=rk, ptr0=ptr, n_moves=len(cl), C03=C03, C01=C01,
                                 L_m=L))
            parts.append((cl, dr_, a, b, ln))
            ptr += len(cl)
    out_dir = faces_path.parent
    np.savez(out_dir / "site_routes.npz",
             cell=np.concatenate([p[0] for p in parts]), dir=np.concatenate([p[1] for p in parts]),
             c03=np.concatenate([p[2] for p in parts]), c01=np.concatenate([p[3] for p in parts]),
             len=np.concatenate([p[4] for p in parts]))
    pd.DataFrame(idx_rows).to_parquet(out_dir / "site_routes_index.parquet", index=False)
    rec = {"faces_table": str(faces_path.relative_to(root)) if faces_path.is_relative_to(root) else str(faces_path),
           "faces_sha256": sha, "k_quarries": k, "n_routes": len(idx_rows), "n_moves": int(ptr),
           "n_sites_with_routes": len(todo), "grid": [H, W], "transform": list(transform)[:6],
           "checks": "every route: sum c03 == C03, sum c01 == C01, |sum len - L_m| < 1e-6 (passed)",
           "wall_s": round(time.time() - t0, 1)}
    (out_dir / "site_routes.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec, indent=1))


if __name__ == "__main__":
    sys.exit(main())
