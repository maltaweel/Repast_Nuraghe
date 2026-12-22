"""Tests for the preprocessing outputs of scripts/prep_cost.py, prep_faces.py, prep_neighbours.py.

Synthetic-grid tests check the kernels; data tests check the written outputs in data/processed/.
The determinism tests rerun prep_faces.py on a small subset twice and on the whole island once (the rebuild
must equal data/processed/site_faces.parquet byte for byte; about 1 min). Face set (D045): the k cheapest distinct
faces by mu-0.3 cost C03, ties (C03, class, face_id); no own sea rows.
"""
import hashlib
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from compute_haul import INF, dijkstra_multi  # noqa: E402
from prep_common import DC, DR, drag_cost_bands, load_config, load_params, p_in, p_out, step_lengths  # noqa: E402
from prep_faces import (DIR_OF, build_sea_graph, land_search, resolve_params, route_legs,  # noqa: E402
                        sea_backtrack, sea_search, sea_trip_h)

CFG_ROOT, CFG = load_config(ROOT / "config.yaml")
PRM = load_params(CFG_ROOT, CFG)
P = resolve_params(PRM)
TP = PRM["transport"]
NODATA = -9999.0


def _faces():
    return pd.read_parquet(p_out(CFG_ROOT, CFG, "site_faces_parquet"))


# ----------------------------------------------------------------------------- 1. cost formula
def test_formula_reproduces_supplied_raster_island_wide():
    import rasterio

    with rasterio.open(p_in(CFG_ROOT, CFG, "dem_tif")) as r:
        dem, nd, cell = r.read(1), r.nodata, r.transform.a
    with rasterio.open(p_in(CFG_ROOT, CFG, "drag_cost_tif")) as r:
        sup = r.read()
    c03 = drag_cost_bands(dem, nd, TP["baseline_mu"], cell)
    assert c03.shape == sup.shape
    assert np.array_equal(c03, sup.astype(np.uint16))  # every cell, every band
    # derived rasters = same formula at mu_short / mu_long (window check), uint16, same move set
    win = (slice(None), slice(4000, 4600), slice(2000, 2600))
    for key, mu in (("cost_mu038_tif", TP["mu_short"]), ("cost_mu01_tif", TP["mu_long"])):
        with rasterio.open(p_out(CFG_ROOT, CFG, key)) as r:
            assert r.count == 8 and r.dtypes[0] == "uint16"
            d = r.read(window=((4000, 4600), (2000, 2600)))
        ref = drag_cost_bands(dem[3999:4601, 1999:2601], nd, mu, cell)[:, 1:-1, 1:-1]
        assert np.array_equal(d, ref)
        assert np.array_equal(d > 0, sup[win] > 0)


def test_formula_hand_values():
    # 1x2 grid, dz = +3 m over 30 m: t = 0.1 -> mu 0.3: |0.4|/0.3*30 = 40; mu 0.1: 2*30 = 60;
    # back (t = -0.1): mu 0.3: 0.2/0.3*30 = 20; mu 0.1: max(0.5, 0) * 30 = 15
    dem = np.array([[10.0, 13.0]], dtype=np.float32)
    E, W = 3, 7
    assert drag_cost_bands(dem, NODATA, 0.3, 30.0)[E - 1, 0, 0] == 40
    assert drag_cost_bands(dem, NODATA, 0.1, 30.0)[E - 1, 0, 0] == 60
    assert drag_cost_bands(dem, NODATA, 0.3, 30.0)[W - 1, 0, 1] == 20
    assert drag_cost_bands(dem, NODATA, 0.1, 30.0)[W - 1, 0, 1] == 15
    dem2 = dem.copy()
    dem2[0, 1] = NODATA
    assert drag_cost_bands(dem2, NODATA, 0.3, 30.0)[E - 1, 0, 0] == 0  # nodata -> no move


# ----------------------------------------------------------------------------- synthetic land world
def _hilly(h=25, w=25, seed=3):
    rng = np.random.default_rng(seed)
    z = np.cumsum(np.cumsum(rng.normal(0, 2.0, (h, w)), 0), 1).astype(np.float32)
    return z - z.min() + 10


def _land_world(cls_cells, site=(12, 12), h=25, w=25):
    dem = _hilly(h, w)
    cell = 30.0
    c03 = drag_cost_bands(dem, NODATA, TP["baseline_mu"], cell).astype(np.uint8)
    c038 = drag_cost_bands(dem, NODATA, TP["mu_short"], cell)
    c01 = drag_cost_bands(dem, NODATA, TP["mu_long"], cell)
    cls_r = np.zeros((h, w), np.uint8)
    face_r = np.zeros((h, w), np.int32)
    for fid, (cl, cells) in enumerate(cls_cells, start=1):
        for r, c in cells:
            cls_r[r, c] = cl
            face_r[r, c] = fid
    return dem, c03, c038, c01, cls_r, face_r, site[0] * w + site[1]


def _run_land(c03, c038, c01, cls_r, face_r, site, allowed=1, k=None, cap=10**7, with_info=False):
    N = c03.shape[1] * c03.shape[2]
    mf = 1000
    outs = (np.zeros(mf, np.int64), np.zeros(mf, np.int64), np.zeros(mf, np.int64), np.zeros(mf, np.int64),
            np.zeros(mf, np.int64), np.zeros(mf), np.zeros(mf))
    dist, stamp, pred = np.zeros(N, np.int64), np.zeros(N, np.int32), np.zeros(N, np.uint8)
    seen = np.zeros(int(face_r.max()) + 2, np.int32)
    slen = step_lengths(30.0)
    nf, capped, settled = land_search(site, allowed, c03, c038, c01, cls_r, face_r, slen, DR, DC, dist, stamp, pred,
                                      seen, 0, k or P["k"], cap, P["mh"], P["vd"], P["vw"], P["lu"],
                                      P["long_m"], *outs)
    if with_info:
        return nf, outs, pred, slen, capped, settled
    return nf, outs, pred, slen


def _brute_c03(c03, cls_r, face_r, site, allowed):
    """C03 of every allowed face by its own forward Dijkstra (compute_haul), sorted by the D023 rule."""
    out = []
    for f in np.unique(face_r[face_r > 0]):
        m = face_r == f
        cl = int(cls_r[m][0])
        if not (allowed >> (cl - 1)) & 1:
            continue
        d, _ = dijkstra_multi(c03, m, DR, DC)
        if 0 <= d[site] < INF:
            out.append((int(d[site]), cl, int(f)))
    return sorted(out)


def _select(nf, outs, cls_r, k):
    """The kept set, as prep_faces.land_site selects it: lexsort by (C03, class, face id), first k."""
    o_face, o_cell, o_c03 = outs[0][:nf], outs[1][:nf], outs[2][:nf]
    cls = cls_r.ravel()[o_cell].astype(np.int64)
    by = np.lexsort((o_face, cls, o_c03))[:k]
    return [(int(o_c03[j]), int(cls[j]), int(o_face[j])) for j in by]


FACES6 = [(1, [(2, 2), (2, 3)]), (1, [(22, 3)]), (1, [(3, 21), (4, 21)]), (1, [(20, 20)]), (1, [(12, 1)]),
          (1, [(1, 12)]), (2, [(12, 14)])]


def test_repricing_on_same_moves_and_route_cost():
    dem, c03, c038, c01, cls_r, face_r, site = _land_world(FACES6)
    nf, (o_face, o_cell, o_c03, o_c038, o_c01, o_L, o_trip), pred, slen = _run_land(c03, c038, c01, cls_r, face_r, site)
    W = c03.shape[2]
    srcs = cls_r == 1
    d03, _ = dijkstra_multi(c03.astype(np.uint8), srcs, DR, DC)  # forward D023 Dijkstra
    assert o_c03[:nf].min() == d03[site]                        # cheapest face = compute_haul cost
    for j in range(nf):
        # walk the stored mu-0.3 route and price every move on each raster
        v, a03, a38, a01, L = int(o_cell[j]), 0, 0, 0, 0.0
        while v != site:
            kk = pred[v]
            r, c = divmod(v, W)
            a03 += int(c03[kk - 1, r, c]); a38 += int(c038[kk - 1, r, c]); a01 += int(c01[kk - 1, r, c])
            L += slen[kk]
            v = (r + DR[kk]) * W + c + DC[kk]
        assert (a03, a38, a01) == (o_c03[j], o_c038[j], o_c01[j])
        assert math.isclose(L, o_L[j])
        # route is optimal at mu 0.3 for this face
        m = face_r == o_face[j]
        dj, _ = dijkstra_multi(c03, m, DR, DC)
        assert dj[site] == o_c03[j]
        # and re-priced, not re-routed: an own mu-0.38 search can only be cheaper or equal
        dj38, _ = dijkstra_multi(c038, m, DR, DC)
        assert dj38[site] <= o_c038[j]


def test_relay_legs_sum_and_handoff_rule():
    dem, c03, c038, c01, cls_r, face_r, site = _land_world(FACES6)
    nf, (o_face, o_cell, o_c03, o_c038, o_c01, o_L, o_trip), pred, slen = _run_land(c03, c038, c01, cls_r, face_r, site)
    W = c03.shape[2]
    for j in range(nf):
        for cmu, tot in ((c038, o_c038[j]), (c01, o_c01[j])):
            hand, l1c, l1l, t03, tmu, tl = route_legs(int(o_cell[j]), site, pred, c03, cmu, slen, DR, DC, P["fracs"],
                                                      int(o_c03[j]))
            assert t03 == o_c03[j] and tmu == tot and math.isclose(tl, o_L[j])
            for q, f in enumerate(P["fracs"]):
                # recompute: cumulative mu-0.3 cost at the hand-off >= f*C03, and < at the cell before
                v, cum, prev = int(o_cell[j]), 0, -1
                while v != hand[q]:
                    kk = pred[v]
                    r, c = divmod(v, W)
                    prev = cum
                    cum += int(c03[kk - 1, r, c])
                    v = (r + DR[kk]) * W + c + DC[kk]
                assert cum >= f * o_c03[j] and (prev < f * o_c03[j] or v == o_cell[j])
                assert 0 <= l1c[q] <= tot and 0 <= l1l[q] <= o_L[j] + 1e-9


def test_relay_legs_sum_in_output():
    df = _faces()
    land = df[df["mode"] == "land"]
    for f in P["fracs"]:
        t = f"f{int(round(f * 100))}"
        assert (land[f"leg1_C_{t}"] + land[f"leg2_C_{t}"] == land.C_site).all()
        assert np.allclose(land[f"leg1_L_{t}"] + land[f"leg2_L_{t}"], land.L_m)
        assert (land[f"leg1_C_{t}"] >= 0).all() and (land[f"leg2_C_{t}"] >= 0).all()
    # leg-1 cost grows with f
    assert (land.leg1_C_f25 <= land.leg1_C_f50).all() and (land.leg1_C_f50 <= land.leg1_C_f75).all()


# ----------------------------------------------------------------------------- C03 face set (D045)
def test_kernel_keeps_exactly_the_k_cheapest_by_c03():
    """Kernel + selection = brute force (each face's own Dijkstra), for every site cell of a hilly world,
    two classes, k = 3 and 5; the search stops early but never misses a cheaper face."""
    dem, c03, c038, c01, cls_r, face_r, _ = _land_world(FACES6)
    W = c03.shape[2]
    for site in (12 * W + 12, 0, 24 * W + 24, 2 * W + 2, 7 * W + 18):
        for allowed in (1, 3):
            brute = _brute_c03(c03, cls_r, face_r, site, allowed)
            for k in (3, 5):
                nf, outs, *_ = _run_land(c03, c038, c01, cls_r, face_r, site, allowed=allowed, k=k)
                assert _select(nf, outs, cls_r, k) == brute[:k]
                assert len(set(outs[0][:nf])) == nf                     # distinct faces
                assert (np.diff(outs[2][:nf]) >= 0).all()               # discovered in C03 order


def test_ties_at_the_boundary_are_all_found_and_broken_by_class_then_id():
    """Flat world: four single-cell faces at the same C03 (4 orthogonal steps); k = 3 keeps the nearer face and
    two of the four by (class, face id); the search must have seen all four before stopping."""
    h = w = 25
    dem = np.full((h, w), 10.0, np.float32)
    c03 = drag_cost_bands(dem, NODATA, TP["baseline_mu"], 30.0).astype(np.uint8)
    c038 = drag_cost_bands(dem, NODATA, TP["mu_short"], 30.0)
    c01 = drag_cost_bands(dem, NODATA, TP["mu_long"], 30.0)
    cls_r = np.zeros((h, w), np.uint8)
    face_r = np.zeros((h, w), np.int32)
    # (face id, class, cell): face 1 is nearest; faces 2-5 tie at 4 x 30 = 120; class 2 sorts after class 1
    for fid, cl, (r, c) in [(1, 1, (12, 10)), (2, 2, (12, 16)), (3, 1, (16, 12)), (4, 2, (8, 12)), (5, 1, (12, 8)),
                            (6, 1, (2, 2))]:
        cls_r[r, c], face_r[r, c] = cl, fid
    site = 12 * w + 12
    nf, outs, *_ = _run_land(c03, c038, c01, cls_r, face_r, site, allowed=3, k=3)
    found = set(outs[0][:nf])
    assert {1, 2, 3, 4, 5} <= found and 6 not in found               # all tied faces seen, stop before face 6
    assert _select(nf, outs, cls_r, 3) == [(60, 1, 1), (120, 1, 3), (120, 1, 5)]
    assert _select(nf, outs, cls_r, 3) == _brute_c03(c03, cls_r, face_r, site, 3)[:3]


def test_cap_stops_the_search():
    dem, c03, c038, c01, cls_r, face_r, site = _land_world(FACES6)
    nf, outs, pred, slen, capped, settled = _run_land(c03, c038, c01, cls_r, face_r, site, k=5, cap=10,
                                                      with_info=True)
    assert capped and settled == 11 and nf <= 5


# ----------------------------------------------------------------------------- output structure
def test_k_cheapest_distinct_faces_in_c03_order():
    df = _faces()
    k = P["k"]
    assert (df["mode"] == "land").all()                               # no own sea rows (D037/D045)
    assert not df.duplicated(["UID", "face_id"]).any()                # distinct faces
    assert (df.face_rank == df.rank_c03).all()
    cls = df.source_class.fillna("")
    key = df.assign(cls=cls).sort_values(["UID", "C03", "cls", "face_id"])
    assert (key.groupby("UID").cumcount().to_numpy() == key.face_rank.to_numpy()).all()  # rank = (C03, class, id)
    n = df.groupby("UID").size()
    special = set(df.loc[df.override | df.local_quarry_assumed, "UID"])
    assert (n[~n.index.isin(special)] == k).all() and (n[n.index.isin(special)] == 1).all()
    assert not df.search_capped.any()                                 # every set is exact (no capped search)
    # the k-th face's C03 bounds every face of the site; ties at the boundary are flagged per site
    assert df.groupby("UID").face_rank.apply(lambda r: list(r) == list(range(len(r)))).all()
    # derived columns: trip formula at the site's mu (reporting only), rails rule
    mh = P["mh"]
    exp = (np.maximum(df.C_site.astype(float), mh) / P["vd"] + np.maximum(df.L_m, mh) / P["vw"]) / 3600 + P["lu"]
    assert np.allclose(df.trip_h, exp)
    assert (df.rails == (df.L_m > P["long_m"])).all()
    assert (df.C_site == np.where(df.rails, df.C01, df.C038)).all()
    assert (df.on_outcrop <= (df.face_rank == 0)).all()               # on_outcrop only at rank 0


def test_boundary_ties_recorded_in_stats():
    import json
    st = json.load(open(p_out(CFG_ROOT, CFG, "site_faces_stats_json")))
    df = _faces()
    tied = set(df.loc[df.tie_at_k, "UID"])
    assert tied == set(st["ties_at_k_boundary"]["uids"])
    assert st["land_searches_capped"] == 0 and not st["capped_uids"]


def test_rank0_land_face_agrees_with_site_haul():
    df = _faces()
    h = pd.read_csv(p_out(CFG_ROOT, CFG, "site_haul_csv")).set_index("UID")
    r0 = df[df.face_rank == 0].set_index("UID")
    assert r0.index.is_unique and set(r0.index) == set(h.index)
    j = r0.merge(h, left_index=True, right_index=True, how="left", suffixes=("", "_h"))
    ov = j.override
    assert (j.source_class == j.source_class_h.fillna("")).all()
    assert (j.C03[~ov].astype(float) == j.haul_raw_flatm[~ov].fillna(0)).all()
    assert (np.maximum(j.C03.astype(float), P["mh"]) == j.haul_flatm).all()
    assert (j.snapped == j.snapped_h).all()
    assert ((j.on_outcrop) == j.flag.str.startswith("on_own_outcrop")).all()
    # and the same route as the mu-re-priced D023 check table (haul_check_by_mu.csv, D032)
    hc = pd.read_csv(ROOT / "data/processed/haul_check_by_mu.csv").set_index("UID")
    j = r0.merge(hc, left_index=True, right_index=True, how="left", suffixes=("", "_hc"))
    assert len(j) == 7167
    for c in ("C03", "C038", "C01"):
        assert (j[c].astype(float) == j[f"{c}_hc"].astype(float)).all(), c
    assert np.allclose(j.L_m, j.L_m_hc, atol=0.01)


# ----------------------------------------------------------------------------- sea landing unit case
def _sea_world():
    """30 x 40 grid; a bay (sea = nodata) in rows 0..20, cols 10..29. Face on the west shore, site on
    the east shore; overland the stone must go round the bay. West shore: flat beach (z 3, slope 0).
    East shore: low cliff (z 4, slope 20) -> hoist landings."""
    H, W, cell = 30, 40, 30.0
    dem = np.full((H, W), 3.0, np.float32)
    slope = np.zeros((H, W), np.float32)
    dem[:, 30:] = 4.0
    slope[:, 30:] = 20.0
    dem[0:21, 10:30] = NODATA
    slope[0:21, 10:30] = NODATA
    c03 = drag_cost_bands(dem, NODATA, TP["baseline_mu"], cell).astype(np.uint8)
    c038 = drag_cost_bands(dem, NODATA, TP["mu_short"], cell)
    valid = (c03 > 0).any(0)
    S = build_sea_graph(dem, NODATA, slope, valid, cell, PRM["sea"])
    return dem, slope, c03, c038, valid, S, cell


def test_sea_landing_classification():
    dem, slope, c03, c038, valid, S, cell = _sea_world()
    has = S["land_blk"] >= 0
    cells = S["dom_cell"][has]
    r, c = np.divmod(cells, dem.shape[1])
    # beach landings only on the west (z 3 <= beach_max_z, slope 0); hoist only on the east (z 4 <= hoist_max_z)
    hz = S["land_hoist"][has]
    assert (hz[c < 10] == 0).all() and (hz[c >= 30] == 4.0).all()
    # attach radius: every landing within attach_radius_blocks * 90 m of its block centre
    assert (S["land_att"][has] <= PRM["sea"]["attach_radius_blocks"] * S["g"] * cell + 1e-9).all()
    # cells far from water are not landings
    assert not ((r > 27) & (c > 12) & (c < 27)).any()
    # land/sea mask: z <= 0 counts as sea
    dem2 = dem.copy()
    dem2[25, 5] = -1.0
    S2 = build_sea_graph(dem2, NODATA, slope, (drag_cost_bands(dem2, NODATA, 0.3, cell) > 0).any(0), cell, PRM["sea"])
    assert not S2["land"][25, 5] and S2["dist_sea"][25, 5] == 0 and S2["n_low_valid"] == 1


def test_sea_face_unit_case():
    dem, slope, c03, c038, valid, S, cell = _sea_world()
    H, W = dem.shape
    cls_r = np.zeros((H, W), np.uint8)
    face_r = np.zeros((H, W), np.int32)
    cls_r[5, 3] = 1
    face_r[5, 3] = 1
    site = 5 * W + 36
    src_ok = S["dist_sea"].ravel()[S["dom_cell"]] <= P["coast_band"]
    n = 2 * S["n_dom"] + S["n_blocks"]
    dist, stamp, pred = np.zeros(n, np.int64), np.zeros(n, np.int32), np.zeros(n, np.int64)
    o_face, o_node = np.zeros(10, np.int64), np.zeros(10, np.int64)
    slen = step_lengths(cell)
    nf, capped, settled = sea_search(int(S["dom_id"].ravel()[site]), 1, np.int64(10**10), 10**7, c038, cls_r, face_r,
                                     src_ok, slen, DR, DC, S["dom_id"], S["dom_cell"], S["land_blk"], S["land_att"],
                                     S["blk_id"], S["blk_r"], S["blk_c"], S["blk_ptr"], S["blk_land"], S["g"], cell,
                                     P["ms_drag"], P["ms_walk"], P["ms_boat"], P["ms_transfer"],
                                     dist, stamp, pred, np.zeros(3, np.int32), 0, o_face, o_node)
    assert nf == 1 and o_face[0] == 1
    C1, L1, la, sea_m, lb, C2, L2, start = sea_backtrack(int(o_node[0]), pred, c038, slen, S["dom_cell"], S["land_att"],
                                                         S["blk_r"], S["blk_c"], S["g"], cell, DIR_OF)
    assert start == 5 * W + 3
    ar, ac = divmod(int(S["dom_cell"][la]), W)
    br, bc = divmod(int(S["dom_cell"][lb]), W)
    assert ac < 10 and bc >= 30                      # loaded on the west beach, landed on the east cliff
    assert S["land_hoist"][la] == 0 and S["land_hoist"][lb] == 4.0
    # flat ground: drag cost = metres (orthogonal 30, diagonal rint(42.43) = 42)
    assert C1 > 0 and C2 > 0 and L1 > 0 and L2 > 0
    assert 0.5 < sea_m / 1000 < 1.0                  # ~20 cells of bay
    trip = sea_trip_h(C1, L1, C2, L2, sea_m / 1000, P)
    # the additive search time is a lower bound of the exact (floored) trip time
    assert dist[o_node[0]] / 3.6e6 <= trip + 1e-3
    # sea beats the overland route round the bay for this face
    srcs = cls_r == 1
    d, p = dijkstra_multi(c03, srcs, DR, DC)
    land_C = int(d[site])
    assert land_C > 1500
    assert trip < (max(land_C, P["mh"]) / P["vd"] + land_C / P["vw"]) / 3600 + P["lu"]


# ----------------------------------------------------------------------------- neighbours
def test_neighbours():
    nb = pd.read_parquet(p_out(CFG_ROOT, CFG, "site_neighbours_parquet"))
    R = PRM["cooperation"]["R_m"]
    assert (nb.UID_a < nb.UID_b).all() and not nb.duplicated(["UID_a", "UID_b"]).any()
    assert (nb.dist_km * 1000 <= R + 1e-6).all()
    assert np.allclose(nb.walk_h, nb.dist_km * 1000 / PRM["transport"]["return_walk_ms"] / 3600)
    s = nb.sea_people_h.dropna()
    assert (s <= PRM["sea"]["people_max_h"] + 1e-9).all() and (s >= PRM["sea"]["people_embark_h"]).all()


# ----------------------------------------------------------------------------- determinism
def test_determinism_two_runs_identical(tmp_path):
    h = pd.read_csv(p_out(CFG_ROOT, CFG, "site_haul_csv"))
    uids = list(h.sort_values("haul_flatm").UID.iloc[::400]) + ["NID0057000", "NID9220200", "NID1261600"]
    f = tmp_path / "uids.txt"
    f.write_text("\n".join(uids))
    digests = []
    frames = []
    for run in (1, 2):
        out = tmp_path / f"faces_{run}.parquet"
        subprocess.run([sys.executable, str(ROOT / "scripts" / "prep_faces.py"), "--config", str(ROOT / "config.yaml"),
                        "--uids", str(f), "--out", str(out), "--workers", "4"], check=True, capture_output=True)
        digests.append(hashlib.sha256(out.read_bytes()).hexdigest())
        frames.append(pd.read_parquet(out))
    assert digests[0] == digests[1]
    pd.testing.assert_frame_equal(frames[0], frames[1])
    # and the subset rows equal the full-run rows
    full = _faces()
    sub = full[full.UID.isin(uids)].reset_index(drop=True)
    pd.testing.assert_frame_equal(frames[0].drop(columns=[c for c in frames[0] if c not in sub]).reset_index(drop=True),
                                  sub[[c for c in frames[0] if c in sub]], check_dtype=False)


def test_determinism_full_rebuild_equals_table(tmp_path):
    """Double build: a fresh whole-island build is byte-identical to data/processed/site_faces.parquet."""
    out = tmp_path / "faces_full.parquet"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "prep_faces.py"), "--config", str(ROOT / "config.yaml"),
                    "--out", str(out), "--workers", "4", "--stats", str(tmp_path / "stats.json")],
                   check=True, capture_output=True)
    assert hashlib.sha256(out.read_bytes()).hexdigest() == \
        hashlib.sha256(p_out(CFG_ROOT, CFG, "site_faces_parquet").read_bytes()).hexdigest()
