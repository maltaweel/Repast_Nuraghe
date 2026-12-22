"""Engine B haul tables that the approved tables do not already hold (SCENARIOS.md 19.6). Preprocessing only.

Approved inputs used as they are (never rebuilt):
  - data/processed/site_haul.csv: the cheapest-outcrop haul at mu 0.3 (haul_flatm, source_class, flag);
  - data/processed/site_faces.parquet face_rank 0: the same route (L_m; C038 / C01 = that route re-priced on the
    mu 0.38 / 0.1 rasters, lead-checked against the reference, D046);
  - data/processed/site_routes.npz: the moves of that route (prep_routes.py; sum c03 == C03 checked).
Provided rasters: data/inputs/costsurface*/ (mu 0.3, 0.38, 0.1) and data/inputs/extra/ (mu 0.05, 0.5).

Built here (data/processed/engineb/, B07-B10, D056):
  lcp_mu038 / lcp_mu01 / lcp_mu005 / lcp_mu05: the site's own (hybrid) stone set, least-cost search ON the provided
    raster of that mu (19.6 "the same on those rasters"; D056 / audit OP085 B1, supersedes the B08 re-pricing);
  lcp_buildstone_mu01: every BUILDSTONE = 1 class, least-cost search on the mu 0.1 raster ("the same at mu 0.1");
  buildstone (mu 0.3): the cheapest cell of any lithology class with BUILDSTONE = 1, reverse Dijkstra of
    prep_faces.land_search on the mu 0.3 raster;
  complexfar: sites with TWR_N >= 3: the cheapest cell of their own stone set at least 3,000 m away (straight line
    from the centre of the site's raster cell to the cell centre; D058), same reverse Dijkstra on mu 0.3; other sites keep the base row.
  Legacy (B08, superseded, kept unchanged because release_r3 reads them): hybrid_mu005 / hybrid_mu05 (rank-0 route
    re-priced) and buildstone_mu01 (the mu 0.3 buildstone route re-priced at mu 0.1).
  lcp_mu03_verify (not written): the lcp kernel at mu 0.3 must reproduce site_haul.csv (cost and on_outcrop).

Columns: UID, C (flat-m at the table's mu), L (m), cls, on_outcrop, src_x, src_y, settled (+ C03 on the mu 0.3
tables). Every table holds UNFLOORED costs and lengths (D057, ADD-2): the minimum haul is applied only in the trip
(model_b/haul.py, resolved transport.min_haul_flatm); sites with no valid cell keep C = L = 0 (local quarry). A sidecar <table>.json records the table's sha256 and the input sha256s.

Usage: .venv313/bin/python -m model_b.prep_haul [--only lcp_mu038,...]  (lcp_mu03_verify: check run, not written)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from compute_haul import IDX_BITS, _heap_pop, _heap_push, snap_sites  # noqa: E402  (read-only reuse)
from prep_common import DC, DR, step_lengths  # noqa: E402

from .haul import PROC, raw_cost  # noqa: E402
from .params import load_yaml, sha256_file  # noqa: E402

OUT_DIR = ROOT / "data/processed/add2/engineb"  # D058 (release_* keep data/processed/engineb)
RASTERS = {
    0.3: "data/inputs/costsurface/sardinia_drag_cost_8dir_mu03_25832_int.tif",
    0.38: "data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu038_25832_int.tif",
    0.1: "data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu01_25832_int.tif",
    0.05: "data/inputs/extra/sardinia_drag_cost_8dir_mu005_25832_int.tif",
    0.5: "data/inputs/extra/sardinia_drag_cost_8dir_mu05_25832_int.tif",
}
TABLES = ("buildstone", "complexfar", "lcp_mu038", "lcp_mu01", "lcp_mu005", "lcp_mu05", "lcp_buildstone_mu01")
LEGACY_TABLES = ("hybrid_mu005", "hybrid_mu05", "buildstone_mu01")  # B08 re-priced (superseded by D056; kept for release_r3)
COMPLEX_MIN_TOWERS = 3
COMPLEX_MIN_DIST_M = 3000.0
VERIFY_EVERY = 25  # kind "verify": every 25th site searched with its own (hybrid) stone set = site_faces rank 0


def read_raster(rel):
    import rasterio
    with rasterio.open(ROOT / rel) as r:
        return r.read(), r.transform


# --------------------------------------------------------------------------- re-priced rank-0 routes
def reprice_rank0(cost):
    """Sum of the raster's band at the departing cell of every move of each site's rank-0 route (site_routes)."""
    z = np.load(ROOT / "data/processed/site_routes.npz")
    idx = pd.read_parquet(ROOT / "data/processed/site_routes_index.parquet")
    i0 = idx[idx["face_rank"] == 0].set_index("UID")
    cell = z["cell"].astype(np.int64)
    W = cost.shape[2]
    mv = cost[z["dir"].astype(np.int64) - 1, cell // W, cell % W].astype(np.int64)
    if (mv == 0).any():
        raise ValueError("a stored route move is impassable on this raster")
    cs = np.concatenate([[0], np.cumsum(mv)])
    c03 = np.concatenate([[0], np.cumsum(z["c03"].astype(np.int64))])
    p0, n = i0["ptr0"].to_numpy(), i0["n_moves"].to_numpy()
    chk = c03[p0 + n] - c03[p0]
    if not np.array_equal(chk, i0["C03"].to_numpy()):
        raise ValueError("site_routes rank-0 moves do not sum to C03")
    return pd.Series(cs[p0 + n] - cs[p0], index=i0.index)


def hybrid_reprice(mu):
    f = pd.read_parquet(PROC / "site_faces.parquet")
    f0 = f[f["face_rank"] == 0].set_index("UID")
    cost, _ = read_raster(RASTERS[mu])
    c = reprice_rank0(cost)
    out = pd.DataFrame({"UID": f0.index, "C": c.reindex(f0.index).fillna(0).astype(np.int64).to_numpy(),
                        "L": f0["L_m"].to_numpy(), "cls": f0["source_class"].to_numpy(),
                        "on_outcrop": f0["on_outcrop"].to_numpy(), "C03": f0["C03"].to_numpy(),
                        "src_x": f0["src_x"].to_numpy(), "src_y": f0["src_y"].to_numpy(), "settled": 0})
    bad = out[(out["C03"] > 0) & (out["C"] == 0)]
    if len(bad):
        raise ValueError(f"{len(bad)} routes with C03 > 0 have no moves")
    return out


# --------------------------------------------------------------------------- reverse search (mu 0.3)
@njit(cache=True)
def rsearch(site, sx, sy, allowed, min_d2, c03, cmu, cls_r, slen, dr, dc, x0, y0, res,
            dist, stamp, pred, tag, cap):
    """prep_faces.land_search's reverse Dijkstra (same heap keys and relaxation order) from `site`.
    Target: a settled cell whose class bit is in `allowed` and whose centre lies >= sqrt(min_d2) m from (sx, sy).
    Among targets of the least cost: lowest class code (alphabetical), then lowest cell index (B09).
    Returns (cell, cost, L, C at cmu, class code, settled, capped)."""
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
    best = -1
    best_c = np.int64(-1)
    best_cl = 0
    settled = 0
    capped = False
    while n > 0:
        key, n = _heap_pop(heap, n)
        u = key & mask
        if stamp[u] == done:
            continue
        du = key >> IDX_BITS
        if best >= 0 and du > best_c:
            break
        stamp[u] = done
        settled += 1
        if settled > cap:
            capped = True
            break
        r = u // W
        c = u - r * W
        cl = cls_r[r, c]
        if cl > 0 and ((allowed >> (cl - 1)) & 1) == 1:
            cx = x0 + (c + 0.5) * res
            cy = y0 - (r + 0.5) * res
            if (cx - sx) * (cx - sx) + (cy - sy) * (cy - sy) >= min_d2:
                if best < 0 or cl < best_cl or (cl == best_cl and u < best):
                    best = u
                    best_c = du
                    best_cl = cl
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
    L = 0.0
    a = np.int64(0)
    if best >= 0:
        v = best
        while v != site:
            kk = pred[v]
            vr = v // W
            vc = v - vr * W
            a += np.int64(cmu[kk - 1, vr, vc])
            L += slen[kk]
            v = (vr + dr[kk]) * W + vc + dc[kk]
    return best, best_c, L, a, best_cl, settled, capped


def _lithology_codes(shape, transform):
    """Class-code raster (1..n, alphabetical) of every lithology STONE class with BUILDSTONE = 1, cell-centre
    rule (all_touched = False, as compute_haul / prep_faces)."""
    import geopandas as gpd
    from rasterio.features import rasterize
    cfg = load_yaml(ROOT / "config.yaml")
    lith = gpd.read_file(ROOT / cfg["inputs"]["lithology_shp"])
    fld = cfg["inputs"]["lithology_field"]
    classes = sorted(lith.loc[lith["BUILDSTONE"] == 1, fld].unique())
    cls_r = np.zeros(shape, dtype=np.uint8)
    for code, cl in enumerate(classes, start=1):
        geoms = [g for g in lith.loc[(lith[fld] == cl) & (lith["BUILDSTONE"] == 1), "geometry"]
                 if g is not None and not g.is_empty]
        m = rasterize(((g, 1) for g in geoms), out_shape=shape, transform=transform, fill=0,
                      all_touched=False, dtype="uint8").astype(bool)
        cls_r[m & (cls_r == 0)] = code
    return classes, cls_r


def search_tables(which):
    """buildstone / buildstone_mu01 / complexfar (one shared set of mu 0.3 searches per kind)."""
    import geopandas as gpd
    cfg = load_yaml(ROOT / "config.yaml")
    c03, T = read_raster(RASTERS[0.3])
    H, W = c03.shape[1:]
    valid = (c03 > 0).any(axis=0)
    classes, cls_r = _lithology_codes((H, W), T)
    sites = gpd.read_file(ROOT / cfg["inputs"]["sites_gpkg"], layer=cfg["inputs"].get("sites_layer", "sites"))
    xs, ys = sites.geometry.x.to_numpy(), sites.geometry.y.to_numpy()
    site_cell, _, _ = snap_sites(xs, ys, T, valid, int(cfg["parameters"]["snap_max_cells"]))
    sets = pd.read_csv(ROOT / cfg["inputs"]["stone_sets_csv"]).set_index("UID")
    code = {c: i + 1 for i, c in enumerate(classes)}
    slen = step_lengths(T.a)
    p = load_yaml(ROOT / cfg["inputs"]["params_yaml"])
    cap = int(p["transport"]["kbest_max_settle"])
    N = H * W
    dist = np.zeros(N, dtype=np.int64)
    stamp = np.zeros(N, dtype=np.int32)
    pred = np.zeros(N, dtype=np.uint8)
    out = {}
    twr = sites["TWR_N"].fillna(1).astype(int).to_numpy()
    ntag = 1
    base = base_table()
    ovr = cfg.get("haul_overrides") or {}
    kinds = (["buildstone"] if {"buildstone", "buildstone_mu01"} & set(which) else []) + \
        (["complexfar"] if "complexfar" in which else []) + (["verify"] if "verify" in which else [])
    for kind in kinds:
        mu_alt = 0.1 if kind == "buildstone" else 0.3
        cmu = read_raster(RASTERS[mu_alt])[0] if mu_alt != 0.3 else c03
        all_bits = sum(1 << (i - 1) for i in code.values())
        rows, rows01 = [], []
        t0 = time.time()
        for i, uid in enumerate(sites["UID"]):
            if kind == "complexfar" and int(twr[i]) < COMPLEX_MIN_TOWERS:
                r = base.loc[uid]
                rows.append(dict(UID=uid, C=r["C"], L=r["L"], cls=r["cls"], on_outcrop=bool(r["on_outcrop"]),
                                 C03=r["C03"], src_x=r["src_x"], src_y=r["src_y"], settled=0))
                continue
            if kind == "verify" and i % VERIFY_EVERY:
                continue
            if kind in ("complexfar", "verify"):
                bits = sum(1 << (code[c] - 1) for c in sets.loc[uid, "stone_set"].split("; "))
                min_d2 = COMPLEX_MIN_DIST_M ** 2 if kind == "complexfar" else 0.0
            else:
                bits, min_d2 = all_bits, 0.0
            s = int(site_cell[i])
            if s < 0 or (kind != "complexfar" and uid in ovr):
                # D024 overrides (on an allowed granite outcrop) / no valid cell: haul 0 on the site's own outcrop
                cl = (ovr.get(uid) or {}).get("source_class", "")
                rec = dict(UID=uid, C=0, L=0.0, cls=cl, on_outcrop=bool(cl), C03=0, src_x=xs[i], src_y=ys[i],
                           settled=0)
                rows.append(rec)
                rows01.append(dict(rec))
                continue
            # D058 (the lead, 5 Nov, all codes): complexfar's 3,000 m is measured from the CENTRE of the site's raster
            # cell (the snapped cell s), not the site point
            rr0, cc0 = divmod(s, W)
            ox, oy = (T.c + (cc0 + 0.5) * T.a, T.f + (rr0 + 0.5) * T.e) if kind == "complexfar" else (xs[i], ys[i])
            cell, cbest, L, cm, cl, settled, capped = rsearch(
                s, float(ox), float(oy), np.int64(bits), float(min_d2), c03, cmu, cls_r, slen, DR, DC,
                float(T.c), float(T.f), float(T.a), dist, stamp, pred, ntag, cap)
            ntag += 1  # stamps must never repeat across searches
            if cell < 0 or capped:
                raise RuntimeError(f"{kind}: no target for {uid} (capped={capped}, settled={settled})")
            rr, cc = divmod(int(cell), W)
            sx, sy = T.c + (cc + 0.5) * T.a, T.f + (rr + 0.5) * T.e
            on = bool(cbest == 0 and int(cell) == s) and kind != "complexfar"
            rec = dict(UID=uid, C=int(cbest), L=float(L), cls=classes[cl - 1], on_outcrop=on, C03=int(cbest),
                       src_x=sx, src_y=sy, settled=int(settled))
            rows.append(rec)
            if kind == "buildstone":
                rows01.append({**rec, "C": int(cm)})
        print(f"{kind}: {len(rows)} sites, {time.time() - t0:.1f} s", flush=True)
        out[kind] = pd.DataFrame(rows)
        if kind == "buildstone":
            out["buildstone_mu01"] = pd.DataFrame(rows01)
        del cmu
    return {k: v for k, v in out.items() if k in which}


# --------------------------------------------------------------------------- least-cost search on each raster (D056)
# 19.6: "mu0.1, mu0.38 | the same on those rasters"; "mu0.05, mu0.5 | the same on ..._mu005_... and ..._mu05_...";
# "buildstone_mu0.1 | the same at mu 0.1". "The same" = haul_flatm, "the least drag cost (flat-metre equivalents)
# from the cheapest allowed outcrop", found on that raster (audit OP085 B1; supersedes the re-pricing of B08).
# Written under NEW names (lcp_*): the re-priced tables stay byte-for-byte for the running release_r3 batch.
LCP_TABLES = {  # table -> (mu of the search raster, stone set)
    "lcp_mu038": (0.38, "hybrid"), "lcp_mu01": (0.1, "hybrid"), "lcp_mu005": (0.05, "hybrid"),
    "lcp_mu05": (0.5, "hybrid"), "lcp_buildstone_mu01": (0.1, "buildstone"), "lcp_mu03_verify": (0.3, "hybrid"),
}


def wait_for_memory(need_mb=1500, poll_s=30, max_wait_s=3600):
    """Memory rule of the fix round: start a heavy step only with >= need_mb available under the 8 GB cgroup."""
    def avail():
        try:
            mx = int(Path("/sys/fs/cgroup/memory.max").read_text().split()[0])
            st = dict(line.split() for line in Path("/sys/fs/cgroup/memory.stat").read_text().splitlines())
            return (mx - int(st["anon"]) - int(st.get("shmem", 0))) / 2 ** 20
        except (OSError, ValueError, KeyError):
            return float("inf")
    t0 = time.time()
    while avail() < need_mb:
        if time.time() - t0 > max_wait_s:
            raise RuntimeError(f"less than {need_mb} MB available for {max_wait_s} s")
        print(f"waiting for memory ({avail():.0f} MB available)", flush=True)
        time.sleep(poll_s)


def lcp_tables(which, sets_csv=None):
    """Per table: the reverse Dijkstra of prep_faces.land_search (rsearch) run ON the table's raster, from the
    snapped site cell to the first settled outcrop cell of an allowed class (the site's stone_set for `hybrid`,
    every BUILDSTONE = 1 class for `buildstone`); outcrop cells by cell centre (STONE_RULE rule 3, as
    compute_haul.py). C = least cost on that raster, L = that path's real length, cls = its class,
    on_outcrop = the site cell itself is an allowed outcrop cell (cost 0; compute_haul's on_own_outcrop rule).
    D024 overrides: on their granite outcrop (C 0, L 0); a site with no valid cell: C 0, off-outcrop (as site_haul)."""
    import geopandas as gpd
    cfg = load_yaml(ROOT / "config.yaml")
    p = load_yaml(ROOT / cfg["inputs"]["params_yaml"])
    cap = int(p["transport"]["kbest_max_settle"])
    c03, T = read_raster(RASTERS[0.3])
    H, W = c03.shape[1:]
    valid = (c03 > 0).any(axis=0)  # site snapping on the mu 0.3 grid, exactly as site_haul.csv / the face table
    del c03
    classes, cls_r = _lithology_codes((H, W), T)
    code = {c: i + 1 for i, c in enumerate(classes)}
    sites = gpd.read_file(ROOT / cfg["inputs"]["sites_gpkg"], layer=cfg["inputs"].get("sites_layer", "sites"))
    xs, ys = sites.geometry.x.to_numpy(), sites.geometry.y.to_numpy()
    site_cell, _, _ = snap_sites(xs, ys, T, valid, int(cfg["parameters"]["snap_max_cells"]))
    # D058: sets_csv = another stone-set file (the stones7 face variant's rails rule); default = the config's
    sets = pd.read_csv(Path(sets_csv) if sets_csv else ROOT / cfg["inputs"]["stone_sets_csv"]).set_index("UID")
    ovr = cfg.get("haul_overrides") or {}
    slen = step_lengths(T.a)
    out = {}
    for name in which:
        mu, kind = LCP_TABLES[name]
        wait_for_memory()
        cost, T2 = read_raster(RASTERS[mu])
        if T2 != T or cost.shape[1:] != (H, W):
            raise ValueError(f"{RASTERS[mu]} is not on the mu 0.3 grid")
        if not np.array_equal((cost > 0).any(axis=0)[site_cell[site_cell >= 0] // W, site_cell[site_cell >= 0] % W],
                              np.ones((site_cell >= 0).sum(), dtype=bool)):
            raise ValueError(f"a snapped site cell has no move on {RASTERS[mu]}")
        N = H * W
        dist = np.zeros(N, dtype=np.int64)
        stamp = np.zeros(N, dtype=np.int32)
        pred = np.zeros(N, dtype=np.uint8)
        all_bits = sum(1 << (i - 1) for i in code.values())
        rows = []
        t0 = time.time()
        for i, uid in enumerate(sites["UID"]):
            s = int(site_cell[i])
            if uid in ovr or s < 0:
                cl = (ovr.get(uid) or {}).get("source_class", "")
                rows.append(dict(UID=uid, C=0, L=0.0, cls=cl, on_outcrop=bool(cl), src_x=xs[i], src_y=ys[i],
                                 settled=0))
                continue
            bits = all_bits if kind == "buildstone" else \
                sum(1 << (code[c] - 1) for c in sets.loc[uid, "stone_set"].split("; "))
            cell, cbest, L, cm, cl, settled, capped = rsearch(
                s, float(xs[i]), float(ys[i]), np.int64(bits), 0.0, cost, cost, cls_r, slen, DR, DC,
                float(T.c), float(T.f), float(T.a), dist, stamp, pred, i + 1, cap)
            if cell < 0 or capped:
                raise RuntimeError(f"{name}: no target for {uid} (capped={capped}, settled={settled})")
            if cm != cbest:
                raise RuntimeError(f"{name}: {uid} path re-sum {cm} != search cost {cbest}")
            rr, cc = divmod(int(cell), W)
            rows.append(dict(UID=uid, C=int(cbest), L=float(L), cls=classes[cl - 1],
                             on_outcrop=bool(cbest == 0 and int(cell) == s),
                             src_x=T.c + (cc + 0.5) * T.a, src_y=T.f + (rr + 0.5) * T.e, settled=int(settled)))
        del cost, dist, stamp, pred
        out[name] = pd.DataFrame(rows)
        print(f"{name}: {len(rows)} sites, {time.time() - t0:.1f} s", flush=True)
    return out


def base_table():
    """Base row (19.6 'base'): site_haul.csv (approved cheapest-outcrop haul at mu 0.3) with the face table's
    rank-0 route length and source cell (B07). C is the UNFLOORED cost (haul.raw_cost; D057, ADD-2): the minimum
    haul is applied only in the trip, from the resolved transport.min_haul_flatm."""
    h = pd.read_csv(PROC / "site_haul.csv").set_index("UID")
    f = pd.read_parquet(PROC / "site_faces.parquet")
    f0 = f[f["face_rank"] == 0].set_index("UID").reindex(h.index)
    return pd.DataFrame({"C": raw_cost(h), "L": f0["L_m"].astype(float),
                         "cls": h["source_class"].astype(str),
                         "on_outcrop": h["flag"].astype(str).str.startswith("on_own_outcrop"),
                         "C03": f0["C03"].astype(np.int64), "src_x": f0["src_x"], "src_y": f0["src_y"],
                         "C038": f0["C038"].astype(float), "C01": f0["C01"].astype(float)}, index=h.index)


def input_hashes(kind):
    rel = ["data/processed/add2/site_haul.csv", "data/processed/add2/site_faces.parquet"]
    if kind in LCP_TABLES:
        cfg = load_yaml(ROOT / "config.yaml")
        rel = [RASTERS[0.3], RASTERS[LCP_TABLES[kind][0]], cfg["inputs"]["lithology_shp"],
               cfg["inputs"]["stone_sets_csv"], cfg["inputs"]["sites_gpkg"], "config.yaml"]
        return {r: sha256_file(ROOT / r) for r in dict.fromkeys(rel)}
    if kind.startswith("hybrid"):
        rel += ["data/processed/site_routes.npz", "data/processed/site_routes_index.parquet",
                RASTERS[0.05 if kind == "hybrid_mu005" else 0.5]]
    else:
        cfg = load_yaml(ROOT / "config.yaml")
        rel += [RASTERS[0.3], cfg["inputs"]["lithology_shp"], cfg["inputs"]["stone_sets_csv"],
                cfg["inputs"]["sites_gpkg"]]
        if kind == "buildstone_mu01":
            rel.append(RASTERS[0.1])
    return {r: sha256_file(ROOT / r) for r in rel}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(TABLES))
    a = ap.parse_args(argv)
    want = [t for t in a.only.split(",") if t]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    built = {}
    for t in want:
        if t == "hybrid_mu005":
            built[t] = hybrid_reprice(0.05)
        elif t == "hybrid_mu05":
            built[t] = hybrid_reprice(0.5)
    srch = [t for t in want if t in ("buildstone", "buildstone_mu01", "complexfar", "verify")]
    if srch:
        built.update(search_tables(srch))
    lcp = [t for t in want if t in LCP_TABLES]
    if lcp:
        built.update(lcp_tables(lcp))
    if "lcp_mu03_verify" in built:  # the lcp kernel at mu 0.3 must reproduce the approved site_haul.csv
        v = built.pop("lcp_mu03_verify").set_index("UID")
        h = pd.read_csv(PROC / "site_haul.csv").set_index("UID").reindex(v.index)
        on = h["flag"].astype(str).str.startswith("on_own_outcrop")
        dc = int((v["C"].astype(float) != raw_cost(h)).sum())  # unfloored costs (D057: no floor in the tables)
        dcls = int(((v["cls"] != h["source_class"].fillna("")) & (v["C"] > 0)).sum())
        don = int((v["on_outcrop"] != on).sum())
        dl = int(((v["L"] - h["path_len_m"].fillna(0)).abs() > 13).sum())
        print(f"lcp verify at mu 0.3 vs site_haul.csv: cost diffs {dc}, class diffs {dcls}, on_outcrop diffs {don}, "
              f"length diffs > 13 m {dl}", flush=True)
        if dc or don:
            raise RuntimeError("the lcp kernel does not reproduce site_haul.csv at mu 0.3")
    if "verify" in built:
        v = built.pop("verify").set_index("UID")
        b = base_table().reindex(v.index)
        dc, dl = (v["C03"] - b["C03"]).abs().max(), (v["L"] - b["L"]).abs().max()
        print(f"verify: {len(v)} sites, max |dC03| {dc}, max |dL| {dl:.6f}, class diffs "
              f"{int((v['cls'] != b['cls']).sum())}", flush=True)
        if dc != 0:
            raise RuntimeError("rsearch does not reproduce the face table's rank-0 cost")
    for t, df in built.items():
        path = OUT_DIR / f"haul_{t}.csv"
        df.to_csv(path, index=False, float_format="%.6f")
        meta = {"table": t, "rows": int(len(df)), "sha256": sha256_file(path), "inputs": input_hashes(t),
                "built_by": "model_b/prep_haul.py"}
        (OUT_DIR / f"haul_{t}.json").write_text(json.dumps(meta, indent=1))
        print(f"wrote {path} ({len(df)} rows)")


if __name__ == "__main__":
    main()
