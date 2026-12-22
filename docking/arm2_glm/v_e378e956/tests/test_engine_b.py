"""Engine B (day-based, SCENARIOS 19-20) unit tests.

Run: .venv/bin/python -m pytest tests/test_engine_b.py -q  (or python tests/test_engine_b.py)
"""
import copy
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from model import params as P          # noqa: E402
from model import engine_b as EB       # noqa: E402


def base_params(**db):
    p = P.load()
    p.setdefault("daybased", {})
    p["daybased"].update(db)
    return p


def tiny_frame(n=6):
    from model import sites as S
    frame = S.load_sites().head(n).reset_index(drop=True)
    frame["uid_int"] = frame["uid_int"].astype(int)
    return frame


def haul_arrays(frame):
    C = frame["C_site"].fillna(frame["haul_flatm"]).to_numpy(float)
    L = frame["L_real_m"].fillna(100.0).to_numpy(float)
    return C, L


def test_pool_target_default():
    """19.5 default: (500x5 + 1300x8 + 700x8) per tower, independent of hours."""
    p = base_params()
    for T in (1, 2, 5):
        pool = EB.pool_target_mh(p, T, False, 1.0, 1.0)
        assert abs(pool - 18500.0 * T) < 1e-6, (T, pool)


def test_pool_target_lit_rules():
    """19.5/19.6 lit rules: quarry/dress/build scale per tower; stair lift by pieces."""
    p = base_params(lit={"quarry": "joints_low", "dress": "webster", "lift": "stair"})
    parts1, parts3 = {}, {}
    pool1 = EB.pool_target_mh(p, 1, False, 1.0, 1.0, parts_out=parts1)
    pool3 = EB.pool_target_mh(p, 3, False, 1.0, 1.0, parts_out=parts3)
    assert pool3 > pool1
    med_n = p["stone"]["tonnes_per_tower"] * 1000.0 / p["stone"]["block_median_kg"]
    stair1 = med_n * p["derived"]["lift_ph_per_piece_stair"] * (1.0 / 0.9) * 0.9
    stair3 = 3 * stair1
    # per-tower parts triple exactly; lift = med pieces x ph
    assert abs(parts3["quarry"] - 3 * parts1["quarry"]) < 1e-6
    assert abs(parts3["dress"] - 3 * parts1["dress"]) < 1e-6
    assert abs(parts3["build"] - 3 * parts1["build"]) < 1e-6
    assert abs(parts1["lift"] - stair1) < 1e-6
    assert abs(parts3["lift"] - stair3) < 1e-6
    assert abs(pool3 - pool1 - (parts3["quarry"] + parts3["dress"] + parts3["build"]
                                + stair3 - parts1["quarry"] - parts1["dress"]
                                - parts1["build"] - stair1)) < 1e-4
    p_ramp = base_params(lit={"lift": "ramp"})
    assert EB.pool_target_mh(p_ramp, 1, False, 1.0, 1.0) > 18500.0


def test_pool_learning_factor():
    p = base_params(lit={"learning": True})
    p["stages"]["learning_rate"] = 0.1
    parts = {}
    with_l = EB.pool_target_mh(p, 4, False, 1.0, 1.0, parts_out=parts)
    f = float(np.mean([(1 - 0.1) ** i for i in range(4)]))
    # SP-22 (addendum k, OP271 item 2): the factor scales quarry/dress/build;
    # lift stays raw
    non_lift = parts["quarry"] + parts["dress"] + parts["build"]
    assert abs(with_l - (non_lift * f + parts["lift"])) < 1e-6


def test_sp22_engine_b_lift_undiscounted():
    """OP271 item 2 / SP-22 (addendum k, superseding SC:851): the engine-B
    learning factor never touches lift, on every lift rule."""
    for lift_rule in ("webster", "stair", "lever", "ramp"):
        p = base_params(lit={"learning": True, "lift": lift_rule})
        p["stages"]["learning_rate"] = 0.15
        parts = {}
        pool = EB.pool_target_mh(p, 3, False, 1.0, 1.0, parts_out=parts)
        lfac = float(np.mean([(1 - 0.15) ** i for i in range(3)]))
        q, dr, b, lift = (parts["quarry"], parts["dress"],
                          parts["build"], parts["lift"])
        assert lift > 0 and lfac < 1.0, (lift_rule, lift, lfac)
        # fails on 9cedcc17, where pool = (q+dr+b+lift) x lfac
        assert abs(pool - ((q + dr + b) * lfac + lift)) < 1e-6, lift_rule


def test_split_blocks_maxcrew():
    """19.3: pieces fit maxcrew; each cut adds a piece; oxen never crew-splits."""
    p = base_params(p_coop=1.0)
    site = EB.BSite(idx=0, uid="x", uid_int=1, towers=1, type="", builders=10,
                    masses=np.array([5000.0, 300.0]), tower_of=np.zeros(2, int),
                    coop=np.ones(10, np.int8), pool_target=0.0)
    pull = p["transport"]["pull_kg_per_person"]
    EB.split_blocks(site, p, sea=False)
    maxcrew = 10
    for m, c in zip(site.block_mass, site.crews):
        assert c <= maxcrew
    # 5000 kg at pull 100 needs crew 50 > maxcrew 10: cut until it fits
    big = [m for m in site.block_mass if m > 300]
    assert big and all(math.ceil(m / pull) <= maxcrew for m in big)
    # oxen: human pull unlimited, no crew-based cuts (19.6)
    site2 = EB.BSite(idx=0, uid="x", uid_int=1, towers=1, type="", builders=10,
                     masses=np.array([5000.0]), tower_of=np.zeros(1, int),
                     coop=np.ones(10, np.int8), pool_target=0.0)
    EB.split_blocks(site2, p, sea=False, oxen=True)
    assert len(site2.block_mass) == 1 and site2.crews == [2]


def test_trip_h_closed_form():
    p = base_params()
    site = EB.BSite(idx=0, uid="x", uid_int=1, towers=1, type="", builders=10,
                    masses=np.zeros(0), tower_of=np.zeros(0, int),
                    coop=np.zeros(10, np.int8), pool_target=0.0,
                    haul_c=5000.0, haul_l=2000.0)
    tr = p["transport"]
    want = (5000.0 / tr["drag_speed_ms"] / 3600.0
            + 2000.0 / tr["return_walk_ms"] / 3600.0
            + tr["load_unload_h"])
    assert abs(EB.trip_h(p, site) - want) < 1e-9
    # floors at the 100 m minimum on both terms
    site.haul_c = 10.0
    site.haul_l = 5.0
    # the floor is min_haul_flatm (15 m since addendum 2), not the old 100
    fl = tr["min_haul_flatm"]
    want_min = (fl / tr["drag_speed_ms"] / 3600.0
                + fl / tr["return_walk_ms"] / 3600.0 + tr["load_unload_h"])
    assert abs(EB.trip_h(p, site) - want_min) < 1e-9


def test_trip_ox_uses_ox_speed():
    p = base_params(lit={"oxen": True})
    site = EB.BSite(idx=0, uid="x", uid_int=1, towers=1, type="", builders=10,
                    masses=np.zeros(0), tower_of=np.zeros(0, int),
                    coop=np.zeros(10, np.int8), pool_target=0.0,
                    haul_c=5000.0, haul_l=2000.0)
    tr = p["transport"]
    want = (5000.0 / 0.75 / 3600.0 + 2000.0 / 0.75 / 3600.0 + tr["load_unload_h"])
    assert abs(EB.trip_ox(p, site) - want) < 1e-9


def _run(p, frame, seed=1):
    C, L = haul_arrays(frame)
    return EB.simulate_island(p, seed, frame, C, L, np.full(len(frame), np.nan))


def test_conservation_and_completion():
    """Every finished site: transport + pool + idle == builders x days x H; pool full."""
    p = base_params(p_coop=1.0)
    p["time"]["phase_frac"] = None
    frame = tiny_frame(6)
    sites = _run(p, frame)
    H = p["time"]["hours_per_day"]
    for s in sites:
        assert s.finish_day > 0, s.uid
        cons = s.mh_transport + s.pool_done + s.mh_idle
        hands = s.builders * (s.finish_day - s.start_day + 1) * H
        assert abs(cons - hands) < 1e-6, (s.uid, cons - hands)
        assert s.pool_done >= s.pool_target - 1e-6
        assert 0 < s.finish_frac <= 1.0


def test_pool_never_runs_ahead():
    """19.4: pool <= target x delivered share at every finish (<= target overall)."""
    p = base_params(p_coop=0.5)
    p["time"]["phase_frac"] = None
    frame = tiny_frame(6)
    sites = _run(p, frame)
    for s in sites:
        assert s.pool_done <= s.pool_target + 1e-6
        assert s.mh_idle >= -1e-9


def test_inter_site_help():
    """19.4: on finish, cooperators join the nearest started unfinished site."""
    p = base_params(p_coop=1.0, inter_site_help=True)
    p["time"]["phase_frac"] = None
    frame = tiny_frame(2)
    frame["x"] = 1000.0   # co-locate: help radius 10 km (19.4)
    frame["y"] = 1000.0
    sites = _run(p, frame)
    finished_first = min(sites, key=lambda s: s.finish_day)
    helped = [s for s in sites if s is not finished_first]
    # the later site receives helpers (its finish has helper hours or helpers>0 at end)
    assert any(h.helpers > 0 or h.mh_help_walk > 0 for h in helped)
    # walk MH charged to the target at 1.39 m/s over the donor distance
    d = float(np.hypot(finished_first.x - helped[0].x, finished_first.y - helped[0].y))
    if helped[0].mh_help_walk > 0:
        donors = int(finished_first.coop.sum()) + finished_first.helpers
        assert abs(helped[0].mh_help_walk - donors * d / 1.39 / 3600.0) < 1.0


def test_site_coop_prob_patchwork():
    """19.4 patchwork: whole site p=1 or 0 by one draw; deterministic in seed."""
    p = base_params(site_coop_prob=0.5)
    p["time"]["phase_frac"] = None
    frame = tiny_frame(4)
    a = _run(p, frame, seed=7)
    b = _run(p, frame, seed=7)
    assert [(int(s.coop.sum()), s.finish_day) for s in a] == \
           [(int(s.coop.sum()), s.finish_day) for s in b]


def test_phased_cohorts_chain():
    """19.1: next cohort starts the day after the previous cohort's last finish."""
    p = base_params(p_coop=1.0)
    p["time"]["phase_frac"] = 0.5   # 2 cohorts
    frame = tiny_frame(6)
    sites = _run(p, frame)
    c0 = [s for s in sites if s.phase == 0]
    c1 = [s for s in sites if s.phase == 1]
    assert c0 and c1
    last0 = max(s.finish_day for s in c0)
    first1 = min(s.start_day for s in c1)
    assert first1 == last0 + 1


def test_oxen_transport_is_two_men_per_piece():
    """19.6 oxen: labour = 2 x trip per piece; ox hours reported separately."""
    p = base_params(lit={"oxen": True})
    p["time"]["phase_frac"] = None
    frame = tiny_frame(3)
    sites = _run(p, frame)
    for s in sites:
        t_ox = EB.trip_ox(p, s)
        # the piece lists free at the transport booking (OP105); pieces survive
        # as blocks + cuts
        want = 2.0 * t_ox * (len(s.masses) + s.n_splits)
        assert abs(s.mh_transport - want) < 1e-6
        assert s.ox_h > 0


def test_seed_determinism():
    p = base_params(p_coop=1.0)
    p["time"]["phase_frac"] = None
    frame = tiny_frame(5)
    a = _run(p, frame, seed=3)
    b = _run(p, frame, seed=3)
    assert [(s.finish_day, round(s.mh_transport, 6)) for s in a] == \
           [(s.finish_day, round(s.mh_transport, 6)) for s in b]


def test_haul_arrays_writable_realistic():
    """R055 regression (pandas CoW): haul_arrays must return WRITABLE arrays on
    every branch - the realistic-rules replacement assigns into C and L, and
    lit.onsite zeroes them. A read-only view from to_numpy() crashed the batch
    runner with 'assignment destination is read-only'."""
    from model import batch_engine_b as BB

    frame = tiny_frame(6)
    root = ROOT  # repo root carries data/used/haul_mu038.csv etc.
    p = base_params(lit_rules="realistic")
    C, L, rules = BB.haul_arrays(p, frame, root)
    assert rules == "realistic"
    assert C.flags.writeable and L.flags.writeable
    longm = L > 1000.0
    if longm.any():   # the replacement actually writes
        C[longm] = 5.0
        assert (C[longm] == 5.0).all()
    # TABLES branch (haul variant) and the frame branch: writable too
    p38 = base_params(lit={"haul": "mu0.38"})
    C2, L2, _ = BB.haul_arrays(p38, frame, root)
    assert C2.flags.writeable and L2.flags.writeable
    C2[:] = 1.0
    p3 = base_params(lit={"haul": "base"})
    C3, L3, _ = BB.haul_arrays(p3, frame, root)
    assert C3.flags.writeable and L3.flags.writeable
    C3[:] = 1.0


def test_realistic_row_end_to_end():
    """One realistic engine-B row, two seeds, small frame - through the batch
    runner exactly as the list runs it (R055 shape)."""
    import os
    import subprocess
    import tempfile

    import yaml

    p = P.load()
    p.setdefault("daybased", {})["lit_rules"] = "realistic"
    p["seeds"]["seeds"] = [1, 2]
    with tempfile.TemporaryDirectory() as td:
        params = Path(td) / "params.yaml"
        yaml.safe_dump(p, open(params, "w"), sort_keys=False)
        out = Path(td) / "out"
        env = {**os.environ, "NURAGHE_PARAMS": str(params),
               "NURAGHE_OUT_DIR": str(out),
               "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
               "MKL_NUM_THREADS": "1", "NUMBA_NUM_THREADS": "1"}
        r = subprocess.run(
            ["mpirun", "--allow-run-as-root", "-np", "2", str(ROOT / ".venv/bin/python"),
             str(ROOT / "src/model/batch_engine_b.py"), "60"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
        assert r.returncode == 0, r.stderr[-800:]
        s = json.loads((out / "summary.json").read_text())
        assert len(s["seeds"]) == 2
        # B4 (E4/SC:942): the summary island total is the sum of the per-site
        # mh_total exactly (builders x elapsed + helper hours + walk)
        import pandas as pd
        for k, sd_ in enumerate(s["seeds"]):
            df = pd.read_csv(out / f"per_site_{sd_}.csv")
            assert abs(s["total_mh"][k] - df["mh_total"].sum()) < 2.0


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"{len(fns)} tests passed")


def _mk_site(p, masses, builders=50):
    return EB.BSite(idx=0, uid="x", uid_int=1, towers=1, type="",
                    builders=builders, masses=np.asarray(masses, float),
                    tower_of=np.zeros(len(masses), dtype=np.int64),
                    coop=np.ones(builders, dtype=np.int64), pool_target=0.0)


def test_b1_crews_row_mu():
    """B1 (E3/SC:857): engine B crews use the row's friction, not 100 kg: a
    500 kg block at mu 0.38 needs ceil(500 / 78.95) = 7 people; rows without
    their own mu keep the 100 kg pull."""
    p = base_params(lit={"mu": 0.38})
    site = _mk_site(p, [500.0])
    EB.split_blocks(site, p, sea=False)
    pull = p["transport"]["f_person_kgf"] / 0.38
    assert abs(pull - 78.95) < 0.01
    assert site.crews == [math.ceil(500.0 / pull)]
    p0 = base_params()
    site0 = _mk_site(p0, [500.0])
    EB.split_blocks(site0, p0, sea=False)
    assert site0.crews == [math.ceil(500.0 / p0["transport"]["pull_kg_per_person"])]


def test_b3_sea_payload_and_hoist():
    """B3 (addendum 6): the sea path splits against the SC:794 payload, and the
    hoist addendum reads the frame's hoist_a_m column."""
    p = base_params()
    p["sea"]["payload_kg"] = 700.0
    site = _mk_site(p, [900.0])
    EB.split_blocks(site, p, sea=True)
    assert len(site.block_mass) == 2 and max(site.block_mass) <= 700.0
    site_land = _mk_site(p, [900.0])
    EB.split_blocks(site_land, p, sea=False)
    assert len(site_land.block_mass) == 1   # no payload cut on land
    # hoist column: build_site adds (0.37/0.9) x hoist_a_m per piece on sea rows
    from model import engine_b as _EB
    frame = tiny_frame(1)
    row = frame.iloc[0].copy()
    row["hoist_a_m"] = 7.5
    s_h = _EB.build_site(p, 1, row, 100.0, 50.0, 3600.0, 1.0)
    s_0 = _EB.build_site(p, 1, row, 100.0, 50.0, None, 1.0)
    n_pieces = len(s_h.masses)
    splits = (s_h.n_splits - s_0.n_splits) * p["stages"]["split_cost_mh"]
    assert abs((s_h.pool_target - s_0.pool_target) - splits
               - (0.37 / 0.9) * 7.5 * n_pieces) < 1e-6


def test_op240_b1_haul_base_mu03():
    """OP240-B1 / SCENARIOS.md 863: base haul is the mu 0.3 raster (C30), not
    the season rails rule (C_site = C01 beyond 1,000 m)."""
    import pandas as pd

    from model import batch_engine_b as GBB
    frame = pd.DataFrame({
        "uid": ["a", "b", "c"],
        "C30": [10.0, 20.0, 30.0],
        "C38": [11.0, 21.0, 31.0],
        "C01": [5.0, 6.0, 7.0],
        "C_site": [5.0, 21.0, 31.0],   # rails: row a sits beyond 1,000 m
        "haul_flatm": [1.0, 2.0, 3.0],
        "L_real_m": [1500.0, 500.0, 800.0],
    })
    C, L, rules = GBB.haul_arrays(base_params(), frame, ROOT / "data")
    assert rules is None
    assert np.allclose(C, [10.0, 20.0, 30.0])   # C30, never C_site
    assert np.allclose(L, [1500.0, 500.0, 800.0])


def test_op240_b3_dress_none_survives_null():
    """OP240-B3 / SC:844: dress=none prices 0. The run list nulls the literal
    "none" (run_harness parse_scalar), so the lit value arrives as None with
    the key present; only an ABSENT key keeps the Webster default."""
    p_none = base_params(lit={"dress": None})
    parts = {}
    EB.pool_target_mh(p_none, 1, False, 1.0, 1.0, parts_out=parts)
    assert parts["dress"] == 0.0
    p_lit_none = base_params(lit={"dress": "none"})
    parts = {}
    EB.pool_target_mh(p_lit_none, 1, False, 1.0, 1.0, parts_out=parts)
    assert parts["dress"] == 0.0
    p_web = base_params(lit={})
    parts = {}
    EB.pool_target_mh(p_web, 1, False, 1.0, 1.0, parts_out=parts)
    assert parts["dress"] > 0.0   # absent key: Webster default stands


def test_op240_b4_webster_classes():
    """OP240-B4 / SCENARIOS.md 842: daybased.lit.classes replaces the per-tower
    tonnage and man-days with Webster's class totals, once per site."""
    st, stages = EB.webster_class.__globals__["WEBSTER_CLASSES"], None
    p2 = base_params(lit={"classes": True})
    parts1, parts2, parts5 = {}, {}, {}
    EB.pool_target_mh(p2, 1, False, 1.0, 1.0, parts_out=parts1)
    EB.pool_target_mh(p2, 2, False, 1.0, 1.0, parts_out=parts2)
    EB.pool_target_mh(p2, 5, False, 1.0, 1.0, parts_out=parts5)
    t1 = WEBSTER_EXPECT[1]
    t2 = WEBSTER_EXPECT[2]
    t5 = WEBSTER_EXPECT[4]
    assert abs(parts1["quarry"] - t1[1] * stages_dh(p2)["quarry"]) < 1e-6
    assert abs(parts2["dress"] - t2[2] * stages_dh(p2)["dress"]) < 1e-6
    assert abs(parts2["quarry"] - t2[1] * stages_dh(p2)["quarry"]) < 1e-6
    assert abs(parts5["build"] - t5[3] * stages_dh(p2)["build"] * 0.5) < 1e-6
    # class totals are once per site: a 2-tower site is NOT 2x a 1-tower class
    assert parts2["quarry"] != 2 * parts1["quarry"]
    # default (no classes) stays per tower
    p_def = base_params()
    parts_def = {}
    EB.pool_target_mh(p_def, 2, False, 1.0, 1.0, parts_out=parts_def)
    assert abs(parts_def["quarry"] - 2 * (500.0 * stages_dh(p_def)["quarry"])) < 1e-6


WEBSTER_EXPECT = {
    1: (1350.0, 500.0, 1300.0, 700.0),
    2: (3100.0, 1200.0, 3000.0, 1600.0),
    4: (6700.0, 2500.0, 6400.0, 3500.0),
}


def stages_dh(p):
    return p["stages"]["webster_day_hours"]


def test_op240_b4_classes_draw_tonnage():
    """OP240-B4 / SC:842: with classes the drawn mass targets the class total,
    not tonnes_per_tower x TWR_N."""
    frame = tiny_frame(3)
    p = base_params(lit={"classes": True})
    for i, row in frame.iterrows():
        s = EB.build_site(p, 7, row, 100.0, 50.0, None, 1.0)
        cl_t = EB.webster_class(int(row.towers))[0]
        assert cl_t * 1000.0 <= s.total_mass < cl_t * 1300.0, (row.towers, s.total_mass)
    p_def = base_params()
    row = frame.iloc[1]
    s = EB.build_site(p_def, 7, row, 100.0, 50.0, None, 1.0)
    assert s.total_mass < WEBSTER_EXPECT[2][0] * 1000.0   # per-tower target is far smaller


def test_op240_b5_realistic_wiring():
    """OP240-B5 / SC:880-884: lit_rules=realistic persists density/learning into
    daybased.lit, the per-site rules reach build_site, and realistic_oxen long
    routes take the mu 0.3 raster (C30), not the rails C_site."""
    import pandas as pd

    from model import batch_engine_b as GBB
    # persisted lit
    p = base_params(lit_rules="realistic_oxen")
    frame = tiny_frame(6)
    db = p.get("daybased", {})
    lit = db.get("lit", {}) or {}
    if db.get("lit_rules") in ("realistic", "realistic_oxen"):
        lit["density"] = True
        lit["learning"] = True
        if db.get("lit_rules") == "realistic_oxen":
            lit["oxen"] = True
        db["lit"] = lit
    assert db["lit"]["density"] is True and db["lit"]["oxen"] is True
    # oxen long routes: C30, never C_site (real uids so the mu038 table joins)
    f2 = tiny_frame(60)
    C, L, rules = GBB.haul_arrays(p, f2, ROOT.parent)
    assert rules == "realistic_oxen"
    longm = (f2["L_real_m"] > 1000.0).to_numpy()
    assert longm.any()
    want_long = f2["C30"].to_numpy(float)[longm]
    assert np.allclose(C[longm], want_long)   # mu 0.3 raster, not rails C_site
    # per-site rules reach build_site through simulate_island's rules array
    qr_arr = np.where(frame["on_outcrop"].fillna(False).to_numpy(bool),
                      "joints_low", "scree")
    t_arr = frame["towers"].to_numpy()
    dr_arr = np.where(t_arr == 1, "none", np.where(t_arr == 2, "webster", "fine"))
    lr_arr = np.where([str(t).startswith("Nuraghe a corridoio") for t in frame["type"]],
                      "lever", "stair")
    # realistic rows always carry persisted lit (density/learning), so pool
    # target takes the literature-rules path
    p_lit = base_params(lit={"density": True, "learning": True})
    sites = EB.simulate_island(p_lit, 3, frame,
                               np.full(len(frame), 100.0),
                               np.full(len(frame), 50.0),
                               np.full(len(frame), np.nan),
                               rules=(qr_arr, dr_arr, lr_arr))
    assert len(sites) == len(frame)
    for s in sites:
        i = int(frame.index[frame["uid"] == s.uid][0])
        dr = str(dr_arr[i])
        parts = s.pool_parts
        if dr == "none":
            assert parts.get("dress", 0.0) == 0.0, (s.uid, dr)
        else:
            assert parts.get("dress", 0.0) > 0.0, (s.uid, dr)
        if str(lr_arr[i]) == "stair":
            assert parts.get("lift", 0.0) > 0.0, s.uid


def test_op240_b6_lift_prices_post_split_pieces():
    """OP240-B6 / SC:848-849: stair and lever lift price n_pieces, the pieces
    actually drawn after splitting, not a tonnage/median estimate."""
    frame = tiny_frame(4)
    p = base_params(lit={"lift": "stair"})
    for seed in (1, 2):
        row = frame.iloc[seed]
        s = EB.build_site(p, seed, row, 100.0, 50.0, None, 1.0)
        ph = p["derived"]["lift_ph_per_piece_stair"]
        want = len(s.crews) * ph * (1.0 / 0.9) * 0.9
        assert abs(s.pool_parts["lift"] - want) < 1e-6, (seed, s.pool_parts["lift"], want)
    p_lever = base_params(lit={"lift": "lever"})
    s = EB.build_site(p_lever, 1, frame.iloc[1], 100.0, 50.0, None, 1.0)
    ph = p_lever["derived"]["lift_ph_per_piece_lever"]
    assert abs(s.pool_parts["lift"] - len(s.crews) * ph) < 1e-6


def test_op240_b7_ramp_per_tower():
    """OP240-B7 / SC:850, SC:542: one straight ramp per tower (x TWR_N)."""
    p = base_params(lit={"lift": "ramp"})
    one = EB.pool_target_mh(p, 1, False, 1.0, 1.0)
    two = EB.pool_target_mh(p, 2, False, 1.0, 1.0)
    three = EB.pool_target_mh(p, 3, False, 1.0, 1.0)
    # webster pool terms scale per tower too; isolate the ramp factor
    lift1 = one - (500.0 * p["stages"]["webster_day_hours"]["quarry"]
                   + 1300.0 * p["stages"]["webster_day_hours"]["dress"]
                   + 700.0 * p["stages"]["webster_day_hours"]["build"]) * 1.0
    lift2 = two - (500.0 * p["stages"]["webster_day_hours"]["quarry"]
                   + 1300.0 * p["stages"]["webster_day_hours"]["dress"]
                   + 700.0 * p["stages"]["webster_day_hours"]["build"]) * 2.0
    lift3 = three - (500.0 * p["stages"]["webster_day_hours"]["quarry"]
                     + 1300.0 * p["stages"]["webster_day_hours"]["dress"]
                     + 700.0 * p["stages"]["webster_day_hours"]["build"]) * 3.0
    assert abs(lift2 - 2 * lift1) < 1e-6, (lift1, lift2)
    assert abs(lift3 - 3 * lift1) < 1e-6, (lift1, lift3)
    assert lift1 > 0


def test_op240_b8_writer_columns():
    """OP240-B8 / SC:942-943: helper hours reported next to the walk, stage
    columns carry the learning factor, and non-literature rows leave the stage
    columns empty."""
    from model import batch_engine_b as GBB
    i = GBB.COLUMNS.index("mh_help")
    assert GBB.COLUMNS[i + 1] == "mh_helpers"
    assert GBB.COLUMNS[i + 2] == "mh_quarry"
    p = base_params(lit={"learning": True})
    p["stages"]["learning_rate"] = 0.15
    parts = {}
    EB.pool_target_mh(p, 3, False, 1.0, 1.0, parts_out=parts)
    want = float(np.mean([(1 - 0.15) ** k for k in range(3)]))
    assert abs(parts["learning_factor"] - want) < 1e-9
    p_nolearn = base_params()
    parts = {}
    EB.pool_target_mh(p_nolearn, 3, False, 1.0, 1.0, parts_out=parts)
    assert "learning_factor" not in parts


# ---- B2 / SC:800-812: cooperation dispatch books whole households ----------

def b2_site(coop, masses, builders=None):
    n = builders if builders is not None else len(coop)
    return EB.BSite(idx=0, uid="x", uid_int=1, towers=1, type="", builders=n,
                    masses=np.asarray(masses, float),
                    tower_of=np.zeros(len(masses), int),
                    coop=np.asarray(coop, np.int8), pool_target=0.0)


def test_b2_household_drags_whole():
    """B2 / SC:807 Reading A: a crew-bearing household books a piece and drags
    it with ALL its members, so transport MH charges the membership, not the
    mass-needed crew; its cooperators drag too, not pool."""
    p = base_params()
    s = b2_site([0, 1, 1, 1, 1, 1, 1, 1, 1, 1], [300.0])   # hh A: 1 non-coop
    EB.split_blocks(s, p, sea=False)
    assert s.crews == [3] and s.maxcrew == 9
    mh, busy = EB.book_transport(s, p, 4.0, 8.0)
    assert abs(mh - 20.0) < 1e-9               # 5 members x 4h, not 3 x 4h
    assert list(busy) == [20.0]


def test_b2_p1_totals_equal_legacy():
    """B2 p=1 invariance: at p_coop = 1 no household has a crew, every piece
    books to cooperators at its c_need in one wave, and the transport total
    equals the pre-B2 booking sum(ceil(mass/pull) x trip) exactly. The
    day-granular timeline (which hands drag which day) is the B2 change by
    design (D-034): totals and pool totals are the invariant, not the
    within-day sequence."""
    p = base_params()
    s = b2_site(np.ones(50, np.int8), [200.0, 350.0, 90.0, 500.0], 50)
    EB.split_blocks(s, p, sea=False)
    needs = list(s.crews)
    pull = p["transport"]["pull_kg_per_person"]
    t_h = 4.0
    mh, busy = EB.book_transport(s, p, t_h, 8.0)
    legacy = sum(c * t_h for c in needs)
    assert abs(mh - legacy) < 1e-9 * max(1.0, legacy)
    assert len(busy) == 1                       # crews plentiful: one wave
    assert busy[0] == sum(needs) * t_h
    for c, m in zip(needs, [200.0, 350.0, 90.0, 500.0]):
        assert c == math.ceil(m / pull)


def test_b2_starvation_books_second_wave():
    """B2 / SC:802 dispatch repeats at every event: pieces the crews cannot
    cover in one cascade wait for the delivery, then book in the next wave."""
    p = base_params()
    s = b2_site([1, 1, 0, 0, 0, 0, 0, 0, 0, 0], [400.0, 400.0, 300.0])
    EB.split_blocks(s, p, sea=False)
    assert s.crews == [4, 4, 3] and s.maxcrew == 5
    mh, busy = EB.book_transport(s, p, 4.0, 8.0)
    assert list(busy) == [40.0, 20.0]           # wave 1: both households, wave 2: hh A
    assert abs(mh - 60.0) < 1e-9                # 3 bookings x 5 members x 4h
    legacy = sum(c * 4.0 for c in s.crews)
    assert abs(legacy - 44.0) < 1e-9            # pre-B2 charge, for the record


def test_b2_coop_crews_return_next_wave():
    """OP271 finding 1 / SC:802+811: cooperator crews booked through step 4
    come back at the wave end like every other crew, so the next cascade can
    book the remaining pieces. Fails on 9cedcc17: the pool crews were debited
    at GB:211 and never restored, dispatch ended after wave 1, pieces stayed
    unbooked (12-coop site, 4 pieces of crew 4: 48 MH booked of 64 owed)."""
    p = base_params()
    s = b2_site(np.ones(12, np.int8), [400.0, 400.0, 400.0, 400.0], 12)
    EB.split_blocks(s, p, sea=False)
    assert s.crews == [4, 4, 4, 4]
    mh, busy = EB.book_transport(s, p, 4.0, 8.0)
    assert list(busy) == [48.0, 16.0]   # wave 1: 3 pieces (12 crew), wave 2: the 4th
    assert abs(mh - 64.0) < 1e-9


def test_b2_household_coop_counted_once():
    """OP271 finding 2 / SC:807-808+811: a booking household's cooperators
    leave the pool while it drags and return at the wave end. Fails on
    9cedcc17: they stayed in free_coop during the cascade (a later piece could
    book them again: 12 crew on a 10-builder site) and were added back on top
    each wave (pool growth 2 -> 4)."""
    p = base_params()
    s = b2_site(np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0], np.int8),
                [400.0, 400.0, 200.0, 200.0, 200.0, 200.0], 10)
    EB.split_blocks(s, p, sea=False)
    assert s.crews == [4, 4, 2, 2, 2, 2]
    mh, busy = EB.book_transport(s, p, 4.0, 8.0)
    # every wave's crew is at most the site's builders; 6 pieces x crew 5 x 4h
    assert max(busy) <= 10 * 4.0
    assert abs(mh - 120.0) < 1e-9


def test_b2_p0_every_household_books_wave1():
    """B2 at p_coop = 0: every household is crew-bearing, capc reads the free
    household membership, and pieces needing the full household book together."""
    p = base_params()
    s = b2_site(np.zeros(10, np.int8), [480.0, 480.0])
    EB.split_blocks(s, p, sea=False)
    assert s.crews == [5, 5] and s.maxcrew == 5
    mh, busy = EB.book_transport(s, p, 4.0, 8.0)
    assert abs(mh - 40.0) < 1e-9 and list(busy) == [40.0]


def test_b2_start_day_is_site_day_1():
    """OP271 finding 3 / SC:946: island days count from start_day, so the start
    day is site-relative day 1 and the first wave drags from it. Fails on
    9cedcc17: d0 = day - start_day is 0 on the start day, so nothing books,
    every non-oxen site gains one idle day and finishes a day later. OP309
    continuous booking removed the wave-schedule list (tp_busy stays the []
    marker), so the property pins through conservation: with the pool at 0,
    hands split into transport + idle only, and a phantom start-day idle day
    would add builders x H on top of the legitimate tail-day leftover."""
    p = base_params(p_coop=1.0)
    p["time"]["phase_frac"] = None
    for k in ("webster_md_per_tower_quarry", "webster_md_per_tower_dress",
              "webster_md_per_tower_build"):
        p["stages"][k] = 0.0          # pool 0: transport alone gates the finish
    frame = tiny_frame(1)
    (s,) = _run(p, frame)
    assert s.tp_busy == []            # dispatch path marker, list gone (OP309)
    H = p["time"]["hours_per_day"]
    hands = s.builders * (s.finish_day - s.start_day + 1) * H
    assert abs(s.mh_transport + s.mh_idle - hands) < 1e-6
    assert s.finish_day > s.start_day
    # booked from the start day: total idle stays under two days of hands
    # (correct: tail-day leftover only; 9cedcc17: + one full phantom day)
    assert s.mh_idle < 2 * s.builders * H


def test_b2_helpers_drag_at_events():
    """OP271 finding 4 / SC:802+818: arrived inter-site helpers join the
    dispatch as free cooperators at the next delivery event, so the helped
    site's remaining pieces book into bigger waves and it finishes earlier
    than the same run without help. Fails on 9cedcc17: the wave schedule was
    fixed at site build from the site's own coop vector, so helpers only added
    pool hands and could never drag."""
    def run(help_on):
        p = base_params(p_coop=1.0, inter_site_help=help_on)
        p["time"]["phase_frac"] = None
        for k in ("webster_md_per_tower_quarry", "webster_md_per_tower_dress",
                  "webster_md_per_tower_build"):
            p["stages"][k] = 0.0      # pool 0: transport alone gates the finish
        frame = tiny_frame(2)
        frame["x"] = 1000.0           # co-locate: inside the help radius (19.4)
        frame["y"] = 1000.0
        return _run(p, frame)

    s_help = run(True)
    s_alone = run(False)
    helped_h = max(s_help, key=lambda s: s.finish_day)
    helped_a = max(s_alone, key=lambda s: s.finish_day)
    assert helped_h.helpers > 0
    assert helped_h.finish_day < helped_a.finish_day
    # helpers move timing, never the charge: the transport total is the sum of
    # crew x trip over all pieces either way
    assert abs(helped_h.mh_transport - helped_a.mh_transport) < 1e-6


def test_b5_realistic_row_friction():
    """OP271 finding 5 / SC:857+880: the lit_rules=realistic rows crew at the
    row's own friction (78.95 kg kept at mu 0.38, 300 kg beyond 1,000 m at mu
    0.1), not the headline 100 kg. Fails on 9cedcc17: split_blocks had no
    per-site pull, so realistic rows pulled 100 kg everywhere."""
    p = base_params()
    s_long = b2_site(np.zeros(10, np.int8), [500.0], 10)
    EB.split_blocks(s_long, p, sea=False, pull_arg=300.0)
    assert s_long.crews == [2]              # ceil(500/300), one piece
    s_kept = b2_site(np.zeros(10, np.int8), [500.0], 10)
    EB.split_blocks(s_kept, p, sea=False, pull_arg=78.95)
    # 78.95 x maxcrew 5 < 500: the block splits, pieces crew 4
    assert s_kept.crews == [4, 4] and s_kept.n_splits == 1


def test_b5_realistic_pulls_helper():
    """OP271 finding 5: the runner-side per-site pull mirrors the SC:880 route
    rule exactly - f/mu_long where the mu 0.38 route exceeds 1,000 m, f/0.38
    kept, independent of the replaced C/L arrays."""
    import pandas as pd

    import model.batch_engine_b as GBB
    p = base_params(lit_rules="realistic")
    frame = tiny_frame(2)
    pulls = GBB.realistic_pulls(p, frame, ROOT.parent.resolve())
    t = pd.read_csv(ROOT.parent / "data" / "used" / "haul_mu038.csv")
    trp = p["transport"]
    for i, uid in enumerate(frame["uid"]):
        L38 = float(t.loc[t["uid"] == uid, "L_real_m"].iloc[0])
        want = trp["f_person_kgf"] / (0.1 if L38 > 1000.0 else 0.38)
        assert abs(float(pulls[i]) - want) < 1e-9


def test_b2_multiday_trip_schedule():
    """B2 / D-034: a trip longer than H occupies its crew across ceil(trip/H)
    days; MH charged crew x trip exactly, split H per day plus the tail."""
    p = base_params()
    s = b2_site(np.ones(50, np.int8), [200.0, 350.0, 90.0, 500.0], 50)
    EB.split_blocks(s, p, sea=False)
    mh, busy = EB.book_transport(s, p, 10.0, 8.0)
    assert list(busy) == [96.0, 24.0]           # 12 crews x (8h + 2h)
    assert abs(mh - 120.0) < 1e-9


def _b2_frame(n=6):
    import pandas as pd
    return pd.DataFrame([dict(uid=f"SYN{i}", uid_int=900000 + i, towers=1,
                              type="Nuraghe semplice", stone_class="granite",
                              x=450000.0 + i, y=4500000.0 + i,
                              C_site=500.0 + 10.0 * i, haul_flatm=1500.0,
                              L_real_m=300.0) for i in range(n)])


def test_b2_e2e_patchwork_and_oxen():
    """B2 end to end on a synthetic frame: a patchwork row finishes with
    mh_transport equal to the booked total; an oxen row keeps the pre-B2
    all-hands consume (no wave schedule, ox hours unchanged)."""
    fr = _b2_frame()
    C = fr["C_site"].to_numpy(float)
    L = fr["L_real_m"].to_numpy(float)
    trip_sea = np.full(len(fr), np.nan)
    p = base_params(p_coop=0.5, site_coop_prob=0.5)
    sites = EB.simulate_island(p, 7, fr, C, L, trip_sea)
    assert all(s.finish_day > 0 for s in sites)
    book = sum(s._t_rem for s in sites)
    mh = sum(s.mh_transport for s in sites)
    assert abs(mh - book) < 1e-6 * max(1.0, abs(book))
    p_ox = base_params()
    p_ox["daybased"]["lit"] = {"oxen": True}
    sites = EB.simulate_island(p_ox, 7, fr, C, L, trip_sea)
    assert all(s.finish_day > 0 for s in sites)
    assert all(s.tp_busy is None for s in sites)
    for s in sites:
        assert s.ox_h > 0.0


def test_w_short_trip_repeats_within_the_working_day():
    """OP297 W / SC:766+804, continued under OP309 continuous booking: a trip
    shorter than the working day repeats within it, and a trip spanning days
    carries its leftover into the next day (SC:766) while a crew returning
    mid-day leaves again at once. One crew-bearing household of 5, four
    crew-1 pieces, trip 2 h: the household (SC:807, all 5 drag every trip)
    makes 4 trips x 5 x 2 h = 40 man-hours on site day 1 and every piece
    books the same day. Fails on 563174b9 (one dispatch per ceil(trip/H)
    days books one trip, then the crew waits: 10 MH, pieces left) and fails
    again if the day booker stops after one cascade."""
    p = base_params()
    s = b2_site(np.zeros(5, np.int8), [80.0] * 4, 5)
    EB.split_blocks(s, p, sea=False)
    assert s.crews == [1, 1, 1, 1]
    st = EB.new_dispatch(s, p)
    assert EB.book_dispatch_day(st, s, 0, 2.0, 8.0) == 40.0
    assert st["remaining"] == 0 and st["trip_left"] == 0.0
    # a trip of H or more carries across days: H per full day plus the tail,
    # and the crew returns at the tail hour with the rest of that day usable
    s2 = b2_site(np.zeros(5, np.int8), [300.0], 5)
    EB.split_blocks(s2, p, sea=False)
    st2 = EB.new_dispatch(s2, p)
    days = [EB.book_dispatch_day(st2, s2, 0, 20.0, 8.0) for _ in range(3)]
    assert days == [40.0, 40.0, 20.0]
    assert st2["remaining"] == 0 and st2["trip_left"] == 0.0


def test_u_finish_mask_tolerates_schedule_drift():
    """OP297 U: the finish test's transport side must tolerate the wave
    schedule's accumulated float drift, which scales with the booked total.
    Real case (R056 seed 1, NID0249800): transport paid in full, pool at
    target, t_rem stuck at 2.06e-09 against the absolute 1e-9 gate, so the
    site idled to the 20,000-day stop and wrote 0 days. Fails on 563174b9."""
    tg = 92500.0
    fin = EB.finish_mask(np.array([2.0583854620781494e-09]),
                         np.array([tg - 6.7e-10]), np.array([tg]),
                         np.array([1678235.9]))
    assert fin[0] == 0
    # a site with real transport or pool work left still does not finish
    assert len(EB.finish_mask(np.array([1.0]), np.array([tg]), np.array([tg]),
                              np.array([1678235.9]))) == 0
    assert len(EB.finish_mask(np.array([0.0]), np.array([tg - 1.0]),
                              np.array([tg]), np.array([1678235.9]))) == 0
    assert len(EB.finish_mask(np.array([0.0]), np.array([tg]), np.array([tg]),
                              np.array([0.0]))) == 1


def test_u_stuck_sites_finish_on_the_real_frame():
    """OP297 U end to end on the R056 subframe: the 34 sites that idled to the
    20,000-day stop on 563174b9 (transport paid in full, pool at target, the
    finish gate missed by 2e-09 of drift) finish and record their MH and
    days. Fails on 563174b9."""
    import csv

    import yaml

    import model.batch_engine_b as GBB
    from model import sites as S

    row = ROOT / "results" / "R056"
    p = yaml.safe_load((row / "parameters_resolved.yaml").read_text())
    rows = list(csv.DictReader(open(row / "per_site_1.csv")))
    done = np.load(row / "done_seed1.npy")
    bad = [r["uid"] for i, r in enumerate(rows) if done[i] < 0]
    assert len(bad) == 34
    ok = [r["uid"] for i, r in enumerate(rows) if done[i] >= 0][:12]
    frame = S.load_sites()
    frame = frame[frame["uid"].isin(set(bad) | set(ok))].reset_index(drop=True)
    C, L, _ = GBB.haul_arrays(p, frame, ROOT.parent.resolve())
    sea_on = p["sea"].get("sea_kn") is not None
    mode = frame["mode"].to_numpy() if "mode" in frame else np.array([""] * len(frame))
    trip_sea = np.where(sea_on & (mode == "sea") & np.isfinite(frame["trip_h"]),
                        frame["trip_h"], np.nan).astype(float)
    sites = EB.simulate_island(p, 1, frame, C, L, trip_sea)
    stuck = [s for s in sites
             if frame.iloc[int(s.idx)]["uid"] in set(bad)]
    assert len(stuck) == 34
    assert all(s.finish_day > 0 for s in stuck)
    assert all(s.mh_transport > 0 for s in stuck)


def test_x_oxen_only_beyond_one_km():
    """OP297 X / SC:880-881: realistic_oxen yokes oxen only to routes over
    1,000 m (the same mu0.38 route raster that picks the long-route friction,
    OP271 finding 5); a site with a route under 1 km is human-dragged and
    takes the B2 dispatch path. Fails on 563174b9: the row-level lit.oxen
    flag yoked every site in the row."""
    import pandas as pd

    import model.batch_engine_b as GBB

    p = base_params(lit_rules="realistic_oxen")
    frame = tiny_frame(3)
    ox = GBB.oxen_routes(p, frame, ROOT.parent.resolve())
    t = pd.read_csv(ROOT.parent / "data" / "used" / "haul_mu038.csv")
    for i, uid in enumerate(frame["uid"]):
        L38 = float(t.loc[t["uid"] == uid, "L_real_m"].iloc[0])
        assert bool(ox[i]) == (L38 > 1000.0)

    # dispatch-level: the runner threads oxen_sites into simulate_island and
    # only the over-1km sites keep the D-034 all-hands consume
    fr = _b2_frame(2)
    C = fr["C_site"].to_numpy(float)
    L = fr["L_real_m"].to_numpy(float)
    trip_sea = np.full(len(fr), np.nan)
    p_ox = base_params()
    p_ox["daybased"]["lit"] = {"oxen": True}
    sites = EB.simulate_island(p_ox, 7, fr, C, L, trip_sea,
                               oxen_sites=np.array([False, True]))
    assert sites[0].tp_busy is not None      # under 1 km: B2 dispatch
    assert sites[1].tp_busy is None          # over 1 km: oxen all-hands
    assert sites[0].ox_h == 0.0
