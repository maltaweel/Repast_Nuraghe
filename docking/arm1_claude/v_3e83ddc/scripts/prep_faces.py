"""Per-site candidate quarry faces (INTERFACE.md A.2 -> data/processed/site_faces.parquet), v3 (D043/D045).

Land faces. A face is an 8-connected component of one lithology class's outcrop cells (cell-centre
rasterisation, as compute_haul.py). For each site a reverse Dijkstra on the supplied mu 0.3 cost
raster runs from the site cell (snapped exactly as compute_haul.py). The first cell of a face that it
settles gives that face's least-cost mu-0.3 route (C03); the same moves are re-priced on the derived
mu 0.38 / 0.1 rasters (C038, C01) and measured in real metres (L_m). Rails if L_m > long_min_haul_m;
C_site = C01 if rails else C038. Relay legs split each kept route at the first route cell whose
cumulative mu-0.3 cost >= f x C03.

Face set (D043, parameter file k_quarries: "the 5 cheapest distinct quarry faces"): the k cheapest
DISTINCT faces by C03, ranked by (C03, class alphabetical, face id) -- the D023 tie rule, so face_rank 0
is the site_haul.csv face. Dijkstra settles cells in C03 order, so faces are discovered in C03 order;
the search stops at the first settled cell whose cost exceeds the k-th face's C03 (exact: every face
tied with the k-th is found first) or at kbest_max_settle settled cells (search_capped). The set does
not depend on drag / walk speed or min_haul (trip_h is stored for reporting only; the model does not
read it). No sea rows: sea faces come only from the reference sea tables (D037). The v2 table (k
fastest by trip time, own sea rows) is kept as site_faces_v2_trip_ranked.parquet; the sea kernels
below are kept only for that record and sea_check.csv (tests), and are not run.

Usage: .venv/bin/python scripts/prep_faces.py [--config config.yaml] [--uids FILE] [--out PATH] [--workers N]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from numba import njit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compute_haul import IDX_BITS, _heap_pop, _heap_push, snap_sites  # noqa: E402
from prep_common import DC, DR, land_sea, load_config, load_params, p_in, p_out, step_lengths  # noqa: E402

# (dr+1, dc+1) -> direction k
DIR_OF = np.zeros((3, 3), dtype=np.int64)
for _k in range(1, 9):
    DIR_OF[DR[_k] + 1, DC[_k] + 1] = _k

MAX_FACES = 1 << 15


# =========================================================================== land kernels
@njit(cache=True)
def land_search(site, allowed, c03, c038, c01, cls_r, face_r, slen, dr, dc,
                dist, stamp, pred, face_seen, tag,
                k, cap, mh, vd, vw, lu, long_m,
                o_face, o_cell, o_c03, o_c038, o_c01, o_L, o_trip):
    """Reverse Dijkstra (mu 0.3) from `site`; records the first settled cell of every allowed face, in
    settling order = nondecreasing C03. Stops at the first settled cell with cost > the k-th face's C03
    (all faces tied with the k-th are recorded) or after `cap` settled cells.

    pred[u] = direction k of the move u -> u + (dr[k], dc[k]) toward the site.
    Returns (n_faces_found, capped, settled).
    """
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
    nf = 0
    settled = 0
    capped = False
    while n > 0:
        key, n = _heap_pop(heap, n)
        u = key & mask
        if stamp[u] == done:
            continue
        du = key >> IDX_BITS
        if nf >= k and du > o_c03[k - 1]:
            break  # exact: no unseen face can cost <= the k-th face's C03
        stamp[u] = done
        settled += 1
        if settled > cap:
            capped = True
            break
        r = u // W
        c = u - r * W
        cl = cls_r[r, c]
        if cl > 0 and ((allowed >> (cl - 1)) & 1) == 1:
            f = face_r[r, c]
            if face_seen[f] != tag + 1:
                face_seen[f] = tag + 1
                v = u
                a = 0
                b = 0
                L = 0.0
                while v != site:
                    kk = pred[v]
                    vr = v // W
                    vc = v - vr * W
                    a += c038[kk - 1, vr, vc]
                    b += c01[kk - 1, vr, vc]
                    L += slen[kk]
                    v = (vr + dr[kk]) * W + vc + dc[kk]
                cs = b if L > long_m else a
                trip = max(cs, mh) / vd / 3600.0 + max(L, mh) / vw / 3600.0 + lu
                if nf < o_face.shape[0]:
                    o_face[nf] = f
                    o_cell[nf] = u
                    o_c03[nf] = du
                    o_c038[nf] = a
                    o_c01[nf] = b
                    o_L[nf] = L
                    o_trip[nf] = trip
                    nf += 1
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
    return nf, capped, settled


@njit(cache=True)
def route_legs(start, site, pred, c03, cmu, slen, dr, dc, fracs, c03_total):
    """Walk the route start -> site; for each f return the hand-off cell (first route cell with
    cumulative mu-0.3 cost >= f x C03), leg-1 cost on `cmu` and leg-1 length (m); also the totals."""
    nb, H, W = c03.shape
    nfr = fracs.shape[0]
    hand = np.empty(nfr, dtype=np.int64)
    l1c = np.empty(nfr, dtype=np.int64)
    l1l = np.empty(nfr)
    v = start
    cum03 = 0
    cumc = 0
    cuml = 0.0
    j = 0
    while True:
        while j < nfr and cum03 >= fracs[j] * c03_total:
            hand[j] = v
            l1c[j] = cumc
            l1l[j] = cuml
            j += 1
        if v == site:
            break
        kk = pred[v]
        vr = v // W
        vc = v - vr * W
        cum03 += c03[kk - 1, vr, vc]
        cumc += cmu[kk - 1, vr, vc]
        cuml += slen[kk]
        v = (vr + dr[kk]) * W + vc + dc[kk]
    while j < nfr:  # only if fracs > 1 (not expected)
        hand[j] = v
        l1c[j] = cumc
        l1l[j] = cuml
        j += 1
    return hand, l1c, l1l, cum03, cumc, cuml


# =========================================================================== sea graph (v2 record only; not run, D045)
def build_sea_graph(dem, nodata, slope, valid, cell, sp):
    """DEM-only land/sea mask (land = z > 0; sea = nodata or z <= 0), distances, 90 m water blocks
    in the coastal band, and landing cells attached to their nearest water block."""
    from scipy.ndimage import distance_transform_edt

    H, W = dem.shape
    land, sea = land_sea(dem, nodata)
    dist_sea = (distance_transform_edt(land) * cell).astype(np.float32)   # land cell -> nearest sea cell
    dist_land = (distance_transform_edt(sea) * cell).astype(np.float32)   # sea cell -> nearest land cell
    g = int(sp["sea_grid_factor"])
    HB, WB = -(-H // g), -(-W // g)
    pad_s = np.zeros((HB * g, WB * g), dtype=np.int32)
    pad_n = np.zeros((HB * g, WB * g), dtype=np.int32)
    pad_s[:H, :W] = sea
    pad_n[:H, :W] = 1
    n_sea = pad_s.reshape(HB, g, WB, g).sum(axis=(1, 3))
    n_in = pad_n.reshape(HB, g, WB, g).sum(axis=(1, 3))
    water = 2 * n_sea >= n_in   # >= 50 % of the block's (in-raster) cells are sea
    cr = np.minimum(np.arange(HB) * g + g // 2, H - 1)
    cc = np.minimum(np.arange(WB) * g + g // 2, W - 1)
    d_centre = dist_land[np.ix_(cr, cc)]
    band = water & (d_centre <= float(sp["sea_band_m"]))
    blk_id = np.full((HB, WB), -1, dtype=np.int32)
    br, bc = np.nonzero(band)
    blk_id[br, bc] = np.arange(br.size, dtype=np.int32)

    dom = valid & (dist_sea <= float(sp["land_band_m"]))
    dom_id = np.full((H, W), -1, dtype=np.int32)
    dr_, dc_ = np.nonzero(dom)
    dom_id[dr_, dc_] = np.arange(dr_.size, dtype=np.int32)
    dom_cell = (dr_.astype(np.int64) * W + dc_)

    beach = land & valid & dom & (dem <= sp["beach_max_z_m"]) & (slope < sp["beach_max_slope_deg"]) & (slope != nodata)
    hoist = land & valid & dom & ~beach & (dem <= sp["hoist_max_z_m"])
    cand = beach | hoist
    lr, lc = np.nonzero(cand)
    att_blk, att_len = attach_landings(lr, lc, blk_id, g, cell, float(sp["attach_radius_blocks"]) * g * cell,
                                       int(math.ceil(sp["attach_radius_blocks"])) + 1)
    ok = att_blk >= 0
    lr, lc, att_blk, att_len = lr[ok], lc[ok], att_blk[ok], att_len[ok]
    land_blk = np.full(dr_.size, -1, dtype=np.int32)
    land_att = np.zeros(dr_.size, dtype=np.float64)
    land_hoist = np.zeros(dr_.size, dtype=np.float64)
    did = dom_id[lr, lc]
    land_blk[did] = att_blk
    land_att[did] = att_len
    land_hoist[did] = np.where(hoist[lr, lc], dem[lr, lc].astype(np.float64), 0.0)
    # CSR: block -> attached landing dom ids (sorted by dom id for determinism)
    order = np.lexsort((did, att_blk))
    ptr = np.zeros(br.size + 1, dtype=np.int64)
    np.add.at(ptr, att_blk.astype(np.int64) + 1, 1)
    ptr = np.cumsum(ptr)
    idx = did[order].astype(np.int64)
    return dict(land=land, dist_sea=dist_sea, dom_id=dom_id, dom_cell=dom_cell, blk_id=blk_id,
                blk_r=br.astype(np.int64), blk_c=bc.astype(np.int64), land_blk=land_blk, land_att=land_att,
                land_hoist=land_hoist, blk_ptr=ptr, blk_land=idx, g=g,
                n_landings=int(ok.sum()), n_beach=int((ok & beach[np.nonzero(cand)]).sum()),
                n_blocks=int(br.size), n_dom=int(dr_.size),
                n_low_valid=int(((dem != nodata) & (dem <= 0)).sum()))


@njit(cache=True)
def attach_landings(lr, lc, blk_id, g, cell, rmax, reach):
    """Nearest coastal-band water block (centre to cell centre, Euclidean <= rmax); ties to the
    lowest block id. Returns (block id or -1, distance m)."""
    HB, WB = blk_id.shape
    n = lr.shape[0]
    ob = np.full(n, -1, dtype=np.int32)
    ol = np.zeros(n)
    for i in range(n):
        R = lr[i] // g
        C = lc[i] // g
        best = np.inf
        bb = -1
        for RR in range(R - reach, R + reach + 1):
            if RR < 0 or RR >= HB:
                continue
            for CC in range(C - reach, C + reach + 1):
                if CC < 0 or CC >= WB:
                    continue
                b = blk_id[RR, CC]
                if b < 0:
                    continue
                dy = (RR * g + g / 2.0) - (lr[i] + 0.5)
                dx = (CC * g + g / 2.0) - (lc[i] + 0.5)
                d = math.sqrt(dx * dx + dy * dy) * cell
                if d <= rmax and (d < best or (d == best and b < bb)):
                    best = d
                    bb = b
        if bb >= 0:
            ob[i] = bb
            ol[i] = best
    return ob, ol


@njit(cache=True)
def sea_search(site_dom, allowed, bound_ms, cap,
               c038, cls_r, face_r, src_ok, slen, dr, dc,
               dom_id, dom_cell, land_blk, land_att, blk_id, blk_r, blk_c, blk_ptr, blk_land, g, cell,
               ms_drag, ms_walk, ms_boat, ms_transfer,
               dist, stamp, pred, face_seen, tag,
               o_face, o_node):
    """Layered reverse Dijkstra (integer ms) from the site: layer 3 (landing B -> site, land),
    sea blocks, layer 1 (face -> landing A, land). Records the first settled layer-1 cell of every
    allowed, coast-band face. Node ids: [0, nD) layer 3, [nD, nD+nS) blocks, [nD+nS, 2nD+nS) layer 1."""
    nb, H, W = c038.shape
    nD = dom_cell.shape[0]
    nS = blk_r.shape[0]
    HB, WB = blk_id.shape
    mask = (np.int64(1) << IDX_BITS) - 1
    heap = np.empty(1 << 16, dtype=np.int64)
    n = 0
    reach = 2 * tag + 1
    done = 2 * tag + 2
    dist[site_dom] = 0
    stamp[site_dom] = reach
    pred[site_dom] = -1
    heap, n = _heap_push(heap, n, np.int64(site_dom))
    nf = 0
    settled = 0
    capped = False
    diag = cell * math.sqrt(2.0) * g
    orth = cell * g
    while n > 0:
        key, n = _heap_pop(heap, n)
        x = key & mask
        if stamp[x] == done:
            continue
        dx_ = key >> IDX_BITS
        if dx_ > bound_ms:
            break
        stamp[x] = done
        settled += 1
        if settled > cap:
            capped = True
            break
        if x < nD or x >= nD + nS:  # land layers
        # ------------------------------------------------------------------ land
            layer1 = x >= nD + nS
            di = x - (nD + nS) if layer1 else x
            u = dom_cell[di]
            r = u // W
            c = u - r * W
            if layer1:
                cl = cls_r[r, c]
                if cl > 0 and src_ok[di] and ((allowed >> (cl - 1)) & 1) == 1:
                    f = face_r[r, c]
                    if face_seen[f] != tag + 1:
                        face_seen[f] = tag + 1
                        if nf < o_face.shape[0]:
                            o_face[nf] = f
                            o_node[nf] = x
                            nf += 1
            else:
                b = land_blk[di]
                if b >= 0:  # landing B: boat arrives here, then land leg to the site
                    y = nD + b
                    nd = dx_ + ms_transfer + np.int64(round(land_att[di] * ms_boat))
                    if stamp[y] != done and (stamp[y] != reach or nd < dist[y]):
                        stamp[y] = reach
                        dist[y] = nd
                        pred[y] = x
                        heap, n = _heap_push(heap, n, (nd << IDX_BITS) | y)
            base = nD + nS if layer1 else 0
            for kk in range(1, 9):
                rr = r - dr[kk]
                cc = c - dc[kk]
                if rr < 0 or rr >= H or cc < 0 or cc >= W:
                    continue
                w = c038[kk - 1, rr, cc]
                if w == 0:
                    continue
                dv = dom_id[rr, cc]
                if dv < 0:
                    continue
                y = base + dv
                nd = dx_ + np.int64(round(w * ms_drag + slen[kk] * ms_walk))
                if stamp[y] != done and (stamp[y] != reach or nd < dist[y]):
                    stamp[y] = reach
                    dist[y] = nd
                    pred[y] = x
                    heap, n = _heap_push(heap, n, (nd << IDX_BITS) | y)
        else:
        # ------------------------------------------------------------------ sea block
            b = x - nD
            R = blk_r[b]
            C = blk_c[b]
            for kk in range(1, 9):
                RR = R + dr[kk]
                CC = C + dc[kk]
                if RR < 0 or RR >= HB or CC < 0 or CC >= WB:
                    continue
                b2 = blk_id[RR, CC]
                if b2 < 0:
                    continue
                y = nD + b2
                ln = diag if (dr[kk] != 0 and dc[kk] != 0) else orth
                nd = dx_ + np.int64(round(ln * ms_boat))
                if stamp[y] != done and (stamp[y] != reach or nd < dist[y]):
                    stamp[y] = reach
                    dist[y] = nd
                    pred[y] = x
                    heap, n = _heap_push(heap, n, (nd << IDX_BITS) | y)
            for j in range(blk_ptr[b], blk_ptr[b + 1]):  # landing A: stone loaded onto the boat here
                di = blk_land[j]
                y = nD + nS + di
                nd = dx_ + ms_transfer + np.int64(round(land_att[di] * ms_boat))
                if stamp[y] != done and (stamp[y] != reach or nd < dist[y]):
                    stamp[y] = reach
                    dist[y] = nd
                    pred[y] = x
                    heap, n = _heap_push(heap, n, (nd << IDX_BITS) | y)
    return nf, capped, settled


@njit(cache=True)
def sea_backtrack(node, pred, c038, slen, dom_cell, land_att, blk_r, blk_c, g, cell, dir_of):
    """Exact legs of a sea route from a layer-1 face node to the site.
    Returns C1, L1, landA_dom, sea_m, landB_dom, C2, L2, start_cell."""
    nb, H, W = c038.shape
    nD = dom_cell.shape[0]
    nS = blk_r.shape[0]
    C1 = 0
    L1 = 0.0
    C2 = 0
    L2 = 0.0
    sea_m = 0.0
    la = -1
    lb = -1
    x = node
    start = dom_cell[node - nD - nS]
    while True:
        y = pred[x]
        if y < 0:
            break
        if x >= nD + nS and y >= nD + nS:      # layer-1 land move
            u = dom_cell[x - nD - nS]
            v = dom_cell[y - nD - nS]
        elif x < nD and y < nD:                # layer-3 land move
            u = dom_cell[x]
            v = dom_cell[y]
        else:
            u = -1
            v = -1
        if u >= 0:
            ur = u // W
            uc = u - ur * W
            vr = v // W
            vc = v - vr * W
            kk = dir_of[vr - ur + 1, vc - uc + 1]
            if x >= nD + nS:
                C1 += c038[kk - 1, ur, uc]
                L1 += slen[kk]
            else:
                C2 += c038[kk - 1, ur, uc]
                L2 += slen[kk]
        elif x >= nD + nS:                     # landing A -> block
            la = x - nD - nS
            sea_m += land_att[la]
        elif x >= nD and y >= nD:              # block -> block
            b1 = x - nD
            b2 = y - nD
            dy = (blk_r[b2] - blk_r[b1]) * g * cell
            dx = (blk_c[b2] - blk_c[b1]) * g * cell
            sea_m += math.sqrt(dx * dx + dy * dy)
        else:                                  # block -> landing B
            lb = y
            sea_m += land_att[lb]
        x = y
    return C1, L1, la, sea_m, lb, C2, L2, start


# =========================================================================== workers
_G: dict = {}
_W: dict = {}


def _land_arrays():
    if "dist" not in _W:
        N = _G["H"] * _G["W"]
        _W["dist"] = np.zeros(N, dtype=np.int32)
        _W["stamp"] = np.zeros(N, dtype=np.int32)
        _W["pred"] = np.zeros(N, dtype=np.uint8)
        _W["face_seen"] = np.zeros(_G["n_faces"] + 1, dtype=np.int32)
        _W["out"] = (np.zeros(MAX_FACES, np.int64), np.zeros(MAX_FACES, np.int64), np.zeros(MAX_FACES, np.int64),
                     np.zeros(MAX_FACES, np.int64), np.zeros(MAX_FACES, np.int64), np.zeros(MAX_FACES),
                     np.zeros(MAX_FACES))
    return _W


def land_site(i):
    """The k cheapest distinct land faces of site i by C03 (D043): row dicts (face_rank = C03 rank) and info."""
    G = _G
    P = G["P"]
    w = _land_arrays()
    s = int(G["site_cell"][i])
    Wd = G["W"]
    k = P["k"]
    o_face, o_cell, o_c03, o_c038, o_c01, o_L, o_trip = w["out"]
    nf, capped, settled = land_search(
        s, int(G["allowed"][i]), G["c03"], G["c038"], G["c01"], G["cls_r"], G["face_r"], G["slen"], DR, DC,
        w["dist"], w["stamp"], w["pred"], w["face_seen"], i,
        k, P["cap"], P["mh"], P["vd"], P["vw"], P["lu"], P["long_m"],
        o_face, o_cell, o_c03, o_c038, o_c01, o_L, o_trip)
    face = o_face[:nf].copy()
    cls = G["cls_r"].ravel()[o_cell[:nf]].astype(np.int64)
    c03 = o_c03[:nf].copy()
    by_c03 = np.lexsort((face, cls, c03))  # D023 tie rule: C03, class alphabetical, face id
    keep = by_c03[:k]
    # ties at the k-th / (k+1)-th boundary: faces outside the set with the same C03 as the k-th face
    n_tied_out = int((c03[by_c03[k:]] == c03[by_c03[k - 1]]).sum()) if nf > k else 0
    r, c = divmod(s, Wd)
    on_cls = int(G["cls_r"][r, c])
    rows = []
    T = G["transform"]
    for q, j in enumerate(keep):
        L = float(o_L[j])
        rails = L > P["long_m"]
        cmu = G["c01"] if rails else G["c038"]
        hand, l1c, l1l, t03, tmu, tl = route_legs(int(o_cell[j]), s, w["pred"], G["c03"], cmu, G["slen"], DR, DC,
                                                  P["fracs"], int(o_c03[j]))
        csite = int(o_c01[j] if rails else o_c038[j])
        assert t03 == o_c03[j] and tmu == csite and abs(tl - L) < 1e-6
        sr, sc = divmod(int(o_cell[j]), Wd)
        rec = dict(UID=G["uids"][i], face_rank=q, mode="land", face_id=int(face[j]),
                   source_class=G["classes"][cls[j] - 1],
                   on_outcrop=bool(o_c03[j] == 0 and on_cls == cls[j] and G["face_r"][r, c] == face[j]),
                   rank_c03=q, trip_h=float(o_trip[j]),
                   C03=int(o_c03[j]), C038=int(o_c038[j]), C01=int(o_c01[j]), L_m=L, rails=bool(rails),
                   mu_site=P["mu_long"] if rails else P["mu_short"], C_site=csite,
                   relay_eligible=bool(o_c03[j] >= P["relay_min"]),
                   src_x=T.c + (sc + 0.5) * T.a, src_y=T.f + (sr + 0.5) * T.e)
        for qq, f in enumerate(P["fracs"]):
            tagf = f"f{int(round(f * 100))}"
            hr, hc = divmod(int(hand[qq]), Wd)
            rec[f"leg1_C_{tagf}"] = int(l1c[qq])
            rec[f"leg1_L_{tagf}"] = float(l1l[qq])
            rec[f"leg2_C_{tagf}"] = int(csite - l1c[qq])
            rec[f"leg2_L_{tagf}"] = float(L - l1l[qq])
            rec[f"handoff_x_{tagf}"] = T.c + (hc + 0.5) * T.a
            rec[f"handoff_y_{tagf}"] = T.f + (hr + 0.5) * T.e
        rows.append(rec)
    info = dict(n_found=int(nf), capped=bool(capped), settled=int(settled), n_kept=int(len(keep)),
                n_tied_out=n_tied_out, kth_c03=int(c03[by_c03[k - 1]]) if nf >= k else -1)
    return i, rows, info


def _sea_arrays():
    if "sdist" not in _W:
        S = _G["S"]
        n = 2 * S["n_dom"] + S["n_blocks"]
        _W["sdist"] = np.zeros(n, dtype=np.int64)
        _W["sstamp"] = np.zeros(n, dtype=np.int32)
        _W["spred"] = np.zeros(n, dtype=np.int64)
        _W["sface_seen"] = np.zeros(_G["n_faces"] + 1, dtype=np.int32)
        _W["sout"] = (np.zeros(MAX_FACES, np.int64), np.zeros(MAX_FACES, np.int64))
    return _W


def sea_trip_h(C1, L1, C2, L2, sea_km, P):
    mh = P["mh"]
    return ((max(C1, mh) + max(C2, mh)) / P["vd"] / 3600 + (max(L1, mh) + max(L2, mh)) / P["vw"] / 3600
            + 2 * P["transfer_h"] + P["boat_factor"] * 2 * sea_km * 1000 / (P["kn"] * P["knot"]) / 3600)


def sea_site(args):
    i, bound_h, land_trips = args
    G, S, P = _G, _G["S"], _G["P"]
    w = _sea_arrays()
    s = int(G["site_cell"][i])
    r, c = divmod(s, G["W"])
    sd = int(S["dom_id"][r, c])
    if sd < 0:
        return i, [], dict(settled=0, capped=False)
    bound_ms = np.int64(min(bound_h * 3.6e6, 2**60 >> IDX_BITS) + 1000) if math.isfinite(bound_h) else np.int64((2**62 >> IDX_BITS) - 1)
    o_face, o_node = w["sout"]
    nf, capped, settled = sea_search(
        sd, int(G["allowed"][i]), bound_ms, P["cap"], G["c038"], G["cls_r"], G["face_r"], S["src_ok"], G["slen"],
        DR, DC, S["dom_id"], S["dom_cell"], S["land_blk"], S["land_att"], S["blk_id"], S["blk_r"], S["blk_c"],
        S["blk_ptr"], S["blk_land"], S["g"], G["cell"], P["ms_drag"], P["ms_walk"], P["ms_boat"], P["ms_transfer"],
        w["sdist"], w["sstamp"], w["spred"], w["sface_seen"], i, o_face, o_node)
    T = G["transform"]
    Wd = G["W"]
    cand = []
    for j in range(nf):
        C1, L1, la, sea_m, lb, C2, L2, start = sea_backtrack(int(o_node[j]), w["spred"], G["c038"], G["slen"],
                                                             S["dom_cell"], S["land_att"], S["blk_r"], S["blk_c"],
                                                             S["g"], G["cell"], DIR_OF)
        if la == lb:  # a boat leg needs two distinct landings
            continue
        sea_km = sea_m / 1000.0
        trip = sea_trip_h(C1, L1, C2, L2, sea_km, P)
        f = int(o_face[j])
        if not trip < bound_h:
            continue
        if f in land_trips and not trip < land_trips[f]:
            continue
        cand.append((trip, C1 + C2, f, C1, L1, la, sea_km, lb, C2, L2, start))
    cand.sort()
    rows = []
    for trip, _, f, C1, L1, la, sea_km, lb, C2, L2, start in cand[:P["k"]]:
        sr, sc = divmod(int(start), Wd)
        ca, cb = int(S["dom_cell"][la]), int(S["dom_cell"][lb])
        ar, ac = divmod(ca, Wd)
        br_, bc_ = divmod(cb, Wd)
        hA, hB = float(S["land_hoist"][la]), float(S["land_hoist"][lb])
        rows.append(dict(UID=G["uids"][i], mode="sea", face_id=f,
                         source_class=G["classes"][int(G["cls_r"][sr, sc]) - 1], on_outcrop=False, trip_h=trip,
                         C1=int(C1), L1=float(L1), sea_km=float(sea_km), C2=int(C2), L2=float(L2),
                         hoist_A_m=hA, hoist_B_m=hB, hoist_m=hA + hB,
                         landing_A_id=ca, landing_B_id=cb,
                         landing_A_type="hoist" if hA > 0 else "beach", landing_B_type="hoist" if hB > 0 else "beach",
                         landing_A_x=T.c + (ac + 0.5) * T.a, landing_A_y=T.f + (ar + 0.5) * T.e,
                         landing_B_x=T.c + (bc_ + 0.5) * T.a, landing_B_y=T.f + (br_ + 0.5) * T.e,
                         src_x=T.c + (sc + 0.5) * T.a, src_y=T.f + (sr + 0.5) * T.e))
    return i, rows, dict(settled=int(settled), capped=bool(capped), n_found=int(nf))


# =========================================================================== main
def resolve_params(prm):
    tp, sp, cp, st, dv = prm["transport"], prm["sea"], prm["cooperation"], prm["stone"], prm["derived"]
    bf = sp["crew"] * sp["boat_pull_kg_per_person"] / sp["payload_kg"]
    assert math.isclose(bf, dv["boat_factor"])
    P = dict(k=int(tp["k_quarries"]), cap=int(tp["kbest_max_settle"]), mh=float(tp["min_haul_flatm"]),
             vd=float(tp["drag_speed_ms"]), vw=float(tp["return_walk_ms"]), lu=float(tp["load_unload_h"]),
             long_m=float(tp["long_min_haul_m"]), mu_short=tp["mu_short"], mu_long=tp["mu_long"],
             fracs=np.array(cp["relay_fractions"], dtype=np.float64), relay_min=float(cp["relay_min_flatm"]),
             transfer_h=float(sp["transfer_h"]), boat_factor=bf, kn=float(sp["sea_kn"]), knot=float(sp["knot_ms"]),
             coast_band=float(sp["coast_band_m"]), snap=int(st["nodata_snap_radius_cells"]),
             allowed_stones=st["allowed_stones"])
    P["ms_drag"] = 1000.0 / P["vd"]          # ms per flat-m (loaded drag)
    P["ms_walk"] = 1000.0 / P["vw"]          # ms per m (walk back)
    P["ms_boat"] = 1000.0 * bf * 2 / (P["kn"] * P["knot"])  # ms per m of sea (out loaded + back empty)
    P["ms_transfer"] = np.int64(round(P["transfer_h"] * 3.6e6))
    return P


def main():
    import faulthandler

    faulthandler.enable()
    import geopandas as gpd
    import pandas as pd
    import rasterio
    from rasterio.features import rasterize
    from rasterio.transform import rowcol
    from scipy import ndimage

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--uids", help="file with one UID per line (subset run, e.g. tests)")
    ap.add_argument("--out", help="override output parquet path")
    ap.add_argument("--workers", type=int)
    ap.add_argument("--stats", help="override the stats JSON path (default: config outputs.site_faces_stats_json)")
    args = ap.parse_args()
    root, cfg = load_config(args.config)
    prm = load_params(root, cfg)
    P = resolve_params(prm)
    assert P["mh"] == float(cfg["parameters"]["min_haul_flatm"]) and P["snap"] == int(cfg["parameters"]["snap_max_cells"])
    nw = min(int(args.workers or cfg["parameters"]["prep_workers"]), 16)
    t0 = time.time()
    tt = {}

    sites = gpd.read_file(p_in(root, cfg, "sites_gpkg"), layer=cfg["inputs"]["sites_layer"])
    sets = pd.read_csv(p_in(root, cfg, "stone_sets_csv"))
    sites = sites.merge(sets, on="UID", how="left", validate="1:1")
    site_classes = [sorted(s.split("; ")) for s in sites.stone_set]
    classes = sorted({c for cl in site_classes for c in cl})
    assert len(classes) <= 16

    with rasterio.open(p_in(root, cfg, "drag_cost_tif")) as r:
        c03 = r.read()
        transform, shape = r.transform, (r.height, r.width)
    with rasterio.open(p_out(root, cfg, "cost_mu038_tif")) as r:
        c038 = r.read()
        assert r.transform == transform
    with rasterio.open(p_out(root, cfg, "cost_mu01_tif")) as r:
        c01 = r.read()
    with rasterio.open(p_in(root, cfg, "dem_tif")) as r:
        dem = r.read(1)
        nodata = r.nodata
    H, W = shape
    cell = transform.a
    assert H * W < 2**IDX_BITS
    valid = (c03 > 0).any(axis=0)
    slen = step_lengths(cell)
    tt["read"] = time.time() - t0

    # Faces: 8-connected components per class; global ids 1.. in class order, then label order.
    lith = gpd.read_file(p_in(root, cfg, "lithology_shp"))
    fld = cfg["inputs"]["lithology_field"]
    cls_r = np.zeros(shape, dtype=np.uint8)
    face_r = np.zeros(shape, dtype=np.int32)
    off = 0
    for ci, cls in enumerate(classes):
        geoms = [g for g in lith.loc[lith[fld] == cls, "geometry"] if g is not None and not g.is_empty]
        m = rasterize(((g, 1) for g in geoms), out_shape=shape, transform=transform, fill=0,
                      all_touched=False, dtype="uint8").astype(bool)
        assert not (cls_r[m] > 0).any(), "overlapping outcrop classes"
        lab, n = ndimage.label(m, structure=np.ones((3, 3), dtype=int))
        cls_r[m] = ci + 1
        face_r[m] = lab[m] + off
        off += n
    n_faces = off
    tt["faces"] = time.time() - t0 - tt["read"]

    # Sites: snapping exactly as compute_haul.py; D024 overrides from config.
    xs, ys = sites.geometry.x.to_numpy(), sites.geometry.y.to_numpy()
    site_cell, snapped, snap_d = snap_sites(xs, ys, transform, valid, P["snap"])
    allowed = np.array([sum(1 << classes.index(c) for c in cl) for cl in site_classes], dtype=np.int64)
    overrides = cfg.get("haul_overrides") or {}
    uids = sites.UID.tolist()
    sel = np.arange(len(sites))
    if args.uids:
        want = [u.strip() for u in open(args.uids) if u.strip()]
        sel = np.array(sorted(uids.index(u) for u in want))

    # report: sites / outcrop cells on valid DEM cells with z <= 0 (sea by the supervisor's rule)
    low = (dem != nodata) & (dem <= 0)
    srow, scol = rowcol(transform, xs, ys)
    srow, scol = np.clip(np.asarray(srow), 0, H - 1), np.clip(np.asarray(scol), 0, W - 1)
    sc_ok = site_cell >= 0
    low_stats = dict(valid_cells_z_le_0=int(low.sum()), sites_point_on_z_le_0=int(low[srow, scol].sum()),
                     sites_routing_cell_on_z_le_0=int(low.ravel()[site_cell[sc_ok]].sum()),
                     outcrop_cells_on_z_le_0=int((low & (cls_r > 0)).sum()),
                     faces_with_cells_on_z_le_0=int(np.unique(face_r[low & (cls_r > 0)]).size))
    del low, dem

    _G.update(P=P, c03=c03, c038=c038, c01=c01, cls_r=cls_r, face_r=face_r, slen=slen, site_cell=site_cell,
              allowed=allowed, uids=uids, classes=classes, W=W, H=H, n_faces=n_faces, transform=transform, cell=cell)
    land_site_ok = [i for i in sel if site_cell[i] >= 0 and uids[i] not in overrides]
    # JIT warm-up in the parent so forked workers inherit compiled code (then drop the work arrays)
    if land_site_ok:
        land_site(land_site_ok[0])
        _W.clear()

    # ---------------- land (no own sea search: sea faces come from the reference sea tables, D037/D045)
    t1 = time.time()
    land_rows, land_info = {}, {}
    with ProcessPoolExecutor(nw, mp_context=get_context("fork")) as pool:  # a dead worker raises, never hangs
        for n_done, (i, rows, info) in enumerate(pool.map(land_site, land_site_ok, chunksize=8), 1):
            land_rows[i], land_info[i] = rows, info
            if n_done % 500 == 0:
                print(f"  land {n_done}/{len(land_site_ok)}  {time.time() - t1:.0f} s", file=sys.stderr, flush=True)
    tt["land"] = time.time() - t1

    # ---------------- assemble (rows already in C03 rank order)
    out = []
    mh = P["mh"]
    trip0 = mh / P["vd"] / 3600 + mh / P["vw"] / 3600 + P["lu"]
    for i in sel:
        uid = uids[i]
        info = land_info.get(i, {})
        base = dict(snapped=bool(snapped[i]), override=False, search_capped=bool(info.get("capped", False)),
                    tie_at_k=bool(info.get("n_tied_out", 0) > 0))
        if uid in overrides:
            ov = overrides[uid]
            rr, cc = rowcol(transform, xs[i], ys[i])
            fid = int(face_r[rr, cc]) if 0 <= rr < H and 0 <= cc < W and cls_r[rr, cc] == classes.index(ov["source_class"]) + 1 else -1
            rec = dict(UID=uid, face_rank=0, mode="land", face_id=fid, source_class=ov["source_class"], on_outcrop=True,
                       rank_c03=0, trip_h=trip0, C03=0, C038=0, C01=0, L_m=0.0, rails=False, mu_site=P["mu_short"],
                       C_site=0, relay_eligible=False, src_x=xs[i], src_y=ys[i],
                       snapped=bool(ov.get("snapped", False)), override=True, search_capped=False, tie_at_k=False)
            for f in P["fracs"]:
                tg = f"f{int(round(f * 100))}"
                rec.update({f"leg1_C_{tg}": 0, f"leg1_L_{tg}": 0.0, f"leg2_C_{tg}": 0, f"leg2_L_{tg}": 0.0,
                            f"handoff_x_{tg}": xs[i], f"handoff_y_{tg}": ys[i]})
            rows = [rec]
        elif site_cell[i] < 0 or not land_rows.get(i):
            # unreachable_policy local_min_haul: no reachable allowed outcrop
            rows = [dict(UID=uid, face_rank=0, mode="land", face_id=-1, source_class="", on_outcrop=False, rank_c03=0,
                         trip_h=trip0, C03=0, C038=0, C01=0, L_m=0.0, rails=False, mu_site=P["mu_short"], C_site=0,
                         relay_eligible=False, local_quarry_assumed=True, **base)]
        else:
            rows = [dict(r, **base) for r in land_rows[i]]
        out.extend(rows)
    df = pd.DataFrame(out)
    if "local_quarry_assumed" not in df:
        df["local_quarry_assumed"] = False
    df["local_quarry_assumed"] = df["local_quarry_assumed"].fillna(False).astype(bool)
    front = ["UID", "face_rank", "mode", "face_id", "source_class", "on_outcrop", "snapped", "override", "trip_h"]
    land_cols = ["rank_c03", "C03", "C038", "C01", "L_m", "rails", "mu_site", "C_site", "relay_eligible"] + [
        f"{a}_{t}" for f in P["fracs"] for t in [f"f{int(round(f * 100))}"]
        for a in ("leg1_C", "leg1_L", "leg2_C", "leg2_L", "handoff_x", "handoff_y")]
    tail = ["src_x", "src_y", "search_capped", "tie_at_k", "local_quarry_assumed"]
    for c in land_cols + tail:
        if c not in df:
            df[c] = pd.NA
    df = df[front + land_cols + tail]
    for c in ("C03", "C038", "C01", "C_site", "rank_c03") + tuple(
            c for c in df.columns if c.startswith(("leg1_C", "leg2_C"))):
        df[c] = df[c].astype("Int64")
    for c in ("rails", "relay_eligible"):
        df[c] = df[c].astype("boolean")
    out_path = Path(args.out) if args.out else p_out(root, cfg, "site_faces_parquet")
    df.to_parquet(out_path, index=False)
    tt["total"] = time.time() - t0

    # ---------------- stats
    land = df
    best_land = df[df.face_rank == 0]
    q = [0, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 1]
    K = P["k"]
    infos = {uids[i]: v for i, v in land_info.items()}
    capped = sorted(u for u, v in infos.items() if v["capped"])
    tied = sorted(u for u, v in infos.items() if v["n_tied_out"] > 0)
    stats = dict(
        rule="k cheapest distinct faces by C03 (mu 0.3); ties C03, class, face_id (D043/D045); no own sea rows",
        n_sites=int(len(sel)), n_rows=int(len(df)), n_faces_island=int(n_faces), k=K, kbest_max_settle=P["cap"],
        low_cells=low_stats,
        land_faces_per_site=land.groupby("UID").size().value_counts().sort_index().to_dict(),
        rails_share_rank0_land=float(best_land.rails.mean()), rails_share_all_land_rows=float(land.rails.mean()),
        C_site_rank0_land_quantiles={str(k): float(v) for k, v in best_land.C_site.astype(float).quantile(q).items()},
        C03_rank0_land_quantiles={str(k): float(v) for k, v in best_land.C03.astype(float).quantile(q).items()},
        C03_rank_kminus1_quantiles={str(k): float(v) for k, v in
                                    land[land.face_rank == K - 1].C03.astype(float).quantile(q).items()},
        ties_at_k_boundary=dict(n_sites=len(tied), n_faces_left_out=int(sum(infos[u]["n_tied_out"] for u in tied)),
                                uids=tied),
        ties_within_set_sites=int(land[land.C03.notna()].duplicated(["UID", "C03"]).groupby(land.UID).any().sum()),
        land_searches_capped=len(capped),
        capped_uids_with_fewer_than_k=[u for u in capped if infos[u]["n_kept"] < K],
        capped_uids=capped,
        sites_fewer_than_k_uncapped=int(sum(1 for v in infos.values() if not v["capped"] and v["n_kept"] < K)),
        land_settled_max=int(max(v["settled"] for v in land_info.values())),
        land_settled_median=float(np.median([v["settled"] for v in land_info.values()])),
        overrides=sorted(overrides), runtime_s={k: round(v, 1) for k, v in tt.items()},
    )
    if args.stats or not args.uids:
        json.dump(stats, open(args.stats or p_out(root, cfg, "site_faces_stats_json"), "w"), indent=1, default=str)
    print(json.dumps(stats, indent=1, default=str))
    print(f"wrote {out_path}")


if __name__ == "__main__":
    sys.exit(main())
