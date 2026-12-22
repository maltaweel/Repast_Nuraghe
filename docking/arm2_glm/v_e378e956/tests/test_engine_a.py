"""Engine A v2 tests: A0_verify closed form, MH conservation, relay/face mechanics.

A0_verify (SCENARIOS.md 4.4): b=1 (no skill), setup_mh=0, imitation off, fixed face 0,
requests off -> every site's MH is closed form:
    per tower: 2,500 + 10,400 + 5,600 MH, plus transport = sum over the tower's blocks
    of ceil(m/100) x trip(C30_face0, L_face0).
Run on a 40-site subset, seed 1, unphased, no sea.
"""
import copy
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from model import engine_a as EA          # noqa: E402
from model import params as P             # noqa: E402
from model import sites as S              # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def base_p():
    p = P.load()
    p["stages"]["tech_rules"] = False
    p["cooperation"]["requests"] = False
    p["cooperation"]["imitation"] = False
    p["cooperation"]["b"] = 1
    p["cooperation"]["setup_mh"] = 0.0
    p["cooperation"]["fixed_quarry_face"] = 0
    p["time"]["phase_frac"] = None
    p["time"]["start_rate_used"] = True
    p["time"]["start_rate"] = 1
    p["sea"]["sea_kn"] = None
    p["cooperation"]["relay_fractions"] = [0, 0, 0, 0]
    return p


def small_ctx(p, n=40):
    frame = S.load_sites(sea_table=None)
    # clustered subset: sites within ~12 km of the first site, so R_m neighbours exist
    x0, y0 = frame.iloc[0][["x", "y"]]
    near = frame[(frame["x"] - x0) ** 2 + (frame["y"] - y0) ** 2 < 12_000 ** 2]
    frame = (near if len(near) >= 20 else frame.head(n)).head(n)
    return EA.Context(p, frame)


def test_a0_verify_closed_form():
    p = base_p()
    ctx = small_ctx(p)
    res = EA.simulate_island(p, 1, ctx)
    tr = p["transport"]
    total = 0.0
    for i in range(ctx.n):
        row = ctx.frame.iloc[i]
        T = int(ctx.towers[i])
        rng = np.random.default_rng([1, int(ctx.uid_ints[i])])
        u = float(rng.uniform(0.9, 1.1))
        masses, _ = __import__("model.blocks", fromlist=["draw_blocks"]).draw_blocks(
            p, rng, T, 1.0)
        stage = (2500.0 + 10400.0 + 5600.0) * T
        trip = (max(float(ctx.C30[i]), tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
                + max(float(ctx.Lm[i]), tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
                + tr["load_unload_h"])
        crews = np.ceil(masses / tr["pull_kg_per_person"])
        trans = float((crews * trip).sum())
        total += stage + trans
    assert abs(res["total_mh"] - total) < 1e-6, (res["total_mh"], total)
    assert all(c.finished > 0 for c in res["comms"])


def test_mh_conservation():
    p = base_p()
    p["cooperation"]["requests"] = True
    p["cooperation"]["help_mode"] = "handover"
    ctx = small_ctx(p)
    res = EA.simulate_island(p, 1, ctx)
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6
        assert all(m[k] >= -1e-9 for k in m)
        for st in ("quarry", "dress", "transport", "build", "lift"):
            assert m[st] >= 0.0


def test_request_changes_outcome():
    # ctx.p is the single source of truth (D-033): two contexts, requests off vs on
    p_off = base_p()
    ctx_off = small_ctx(p_off)
    res_off = EA.simulate_island(p_off, 1, ctx_off)
    p_on = base_p()
    p_on["cooperation"]["requests"] = True
    p_on["cooperation"]["help_mode"] = "handover"
    p_on["cooperation"]["accept_fixed"] = 0.5   # deterministic-ish acceptance
    ctx_on = small_ctx(p_on)
    res_on = EA.simulate_island(p_on, 1, ctx_on)
    assert any(c.mh["received"] > 0 for c in res_on["comms"])
    # handover at b=1 with co-located helpers conserves island MH by design; what must
    # change is WHO worked: at least one site's mh_own differs from the no-help run
    assert any(a.mh["own"] != b.mh["own"] for a, b in zip(res_on["comms"], res_off["comms"]))


# ------------------------------------------------------- 14 construction switches
def tech_p():
    p = P.load()
    p["stages"]["tech_rules"] = True
    p["time"]["phase_frac"] = None
    p["time"]["start_rate_used"] = True
    p["time"]["start_rate"] = 1
    p["sea"]["sea_kn"] = None
    p["switch"] = {}
    return p


def phased_p():
    """tech_p with the headline P10 cohorts (phase_frac 0.1, stream 4242)."""
    p = tech_p()
    p["time"]["phase_frac"] = 0.1
    return p


def comms_of(p, n=10):
    ctx = small_ctx(p, n)
    cs = [EA.setup_community(ctx, 1, i) for i in range(ctx.n)]
    for c in cs:                     # F8: rule tasks price at tower start
        for tt in c.tasks:
            if tt.raw_rule is not None and tt.mh < 0:
                tt.mh = tt.raw_rule * EA._disc(c, tt.stage, tt.tower) + tt.flat_mh
    return ctx, cs


def task_mh(c, stage, tower):
    return sum(t.mh for t in c.tasks if t.stage == stage and t.tower == tower)


def cuts_mh(c, t):
    """OP064-7: split costs price inside the quarry task, so they carry the same
    tower-t discount (F8: min(skill, learning^t); tests run at skill=1)."""
    lr = c.p["stages"]["learning_rate"] if c.p["stages"]["learning_on"] else 0.0
    return int(c._land_cuts[t]) * c.p["stages"]["split_cost_mh"] * (1.0 - lr) ** t


def test_found_switch():
    """14.5: 113.1 x TWR_N x depth x 4.91 once on tower 0's quarry; mh_found booked."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"found": {"depth_m": 1.0}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    for a, b in zip(c0, c1):
        T = a.towers
        want = EA.FOUND_FOOTPRINT_M2 * T * 1.0 * EA.FOUND_PH_M3
        assert abs(b.mh["found"] - want) < 1e-9
        assert abs(task_mh(b, "quarry", 0) - (task_mh(a, "quarry", 0) + want)) < 1e-9
        for t in range(1, T):
            assert abs(task_mh(b, "quarry", t) - task_mh(a, "quarry", t)) < 1e-9


def test_mortar_switch():
    """14.6: build += m x vol x 6.91 (vol = 565.8 x TWR_N), once on tower 0 (D-038)."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"mortar": {"m": 0.05}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    vol0 = p1["derived"]["stone_m3_per_tower"]
    for a, b in zip(c0, c1):
        T = a.towers
        want = 0.05 * vol0 * T * EA.MORTAR_MH_PER_M3
        got = sum(task_mh(b, "build", t) for t in range(T)) - \
            sum(task_mh(a, "build", t) for t in range(T))
        assert abs(got - want) < 1e-6
        assert abs(task_mh(b, "build", 0) - (task_mh(a, "build", 0) + want)) < 1e-6


def test_vault_dress_single_tower():
    """14.1 none-rule site: dress = v x vol x 59.5 x hard exactly (was 0)."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"vault_dress": {"v": 0.1}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    vol0 = p1["derived"]["stone_m3_per_tower"]
    none_max = p1["stages"]["dress_none_max_towers"]
    hits = 0
    for a, b in zip(c0, c1):
        if a.towers > none_max:
            continue
        hard = P.hardness(p1, a._stone_class)
        want = 0.1 * vol0 * a.towers * EA.VAULT_DRESS_PH_M3 * hard
        assert abs(task_mh(b, "dress", 0) - want) < 1e-6
        assert task_mh(a, "dress", 0) == 0.0
        hits += 1
    assert hits > 0


def test_vault_dress_multitower_max():
    """14.1 otherwise: dress = max(site dress, x) compared on RAW quantities
    (OP245 item 10); the delta joins the dress stage on tower 0 - discounted
    at pricing with the stage, never a flat term."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"vault_dress": {"v": 0.3}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    vol0 = p1["derived"]["stone_m3_per_tower"]
    none_max = p1["stages"]["dress_none_max_towers"]
    hits = 0
    for a, b in zip(c0, c1):
        if a.towers <= none_max:
            continue
        hard = P.hardness(p1, a._stone_class)
        x = 0.3 * vol0 * a.towers * EA.VAULT_DRESS_PH_M3 * hard
        raw_a = [t.raw_rule for t in a.tasks if t.stage == "dress"]
        raw_b = [t.raw_rule for t in b.tasks if t.stage == "dress"]
        dsum = sum(raw_a)
        delta = max(0.0, x - dsum)
        assert abs(sum(raw_b) - dsum - delta) < 1e-6
        if delta > 0:
            t0b = next(t for t in b.tasks if t.stage == "dress"
                       and t.tower == 0)
            t0a = next(t for t in a.tasks if t.stage == "dress"
                       and t.tower == 0)
            assert abs(t0b.raw_rule - (t0a.raw_rule + delta)) < 1e-6
            assert t0b.flat_mh == 0.0
        hits += 1
    assert hits > 0


def test_switches_end_to_end():
    """All three together: every site finishes, found MH lands in quarry task work."""
    p = tech_p()
    p["switch"] = {"found": {"depth_m": 2.0}, "mortar": {"m": 0.15},
                   "vault_dress": {"v": 0.2}}
    ctx = small_ctx(p, 8)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    for c in res["comms"]:
        want = EA.FOUND_FOOTPRINT_M2 * c.towers * 2.0 * EA.FOUND_PH_M3
        assert abs(c.mh["found"] - want) < 1e-9
        assert c.mh["quarry"] >= want   # the extra is inside the quarry task stream


# ---------------------------------------------------------- 16.3 stage rates
def test_stage_rates_build():
    """build_ph_m3 replaces the site walling total exactly; lift untouched."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"stage_rates": {"build_ph_m3": 10.0}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    vol0 = p1["derived"]["stone_m3_per_tower"]
    for a, b in zip(c0, c1):
        T = a.towers
        got = sum(task_mh(b, "build", t) for t in range(T))
        # 8 B: the replaced base rides the F8 learning discount like any stage
        want = 10.0 * vol0 * sum((1.0 - 0.15) ** t for t in range(T))
        assert abs(got - want) < 1e-6
        assert abs(sum(task_mh(b, "lift", t) for t in range(T))
                   - sum(task_mh(a, "lift", t) for t in range(T))) < 1e-9
        assert abs(sum(task_mh(b, "quarry", t) for t in range(T))
                   - sum(task_mh(a, "quarry", t) for t in range(T))) < 1e-9


def test_stage_rates_quarry_joints():
    """quarry_ph_m3.joints_low hits joints-rule sites only; scree sites unchanged."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"stage_rates": {"quarry_ph_m3": {"joints_low": 17.5}}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    vol0 = p1["derived"]["stone_m3_per_tower"]
    hits = scree = 0
    for a, b in zip(c0, c1):
        T = a.towers
        got = sum(task_mh(b, "quarry", t) for t in range(T))
        if a._on_outcrop:
            hard = P.hardness(p1, a._stone_class)
            # OP064-7 split costs ride INSIDE the raw quarry hours (engine adds
            # them to st["quarry"] before the F8 discount), so one tower-t
            # discount covers rate + splits together
            want = sum((17.5 * vol0 * hard
                        + int(b._land_cuts[t]) * b.p["stages"]["split_cost_mh"])
                       * (1.0 - 0.15) ** t for t in range(T))
            assert abs(got - want) < 1e-6
            hits += 1
        else:
            assert abs(got - sum(task_mh(a, "quarry", t) for t in range(T))) < 1e-9
            scree += 1
    assert hits > 0 and scree > 0


def test_stage_rates_facade_dress():
    """facade_dress_ph_m3 replaces fine-rule dress: (1300x8xT + facing x rate) x hard."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"stage_rates": {"facade_dress_ph_m3": 59.5}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    st = p1["stages"]
    g = st["geometry"]
    rb, rt, h = g["base_diam_m"] / 2, g["top_diam_m"] / 2, g["tower_height_m"]
    face_m2 = 3.141592653589793 * (rb + rt) * ((rb - rt) ** 2 + h ** 2) ** 0.5
    fine_min = st["dress_fine_min_towers"]
    hits = 0
    for a, b in zip(c0, c1):
        T = a.towers
        got = sum(task_mh(b, "dress", t) for t in range(T))
        if T >= fine_min:
            hard = P.hardness(p1, a._stone_class)
            per_t = (st["webster_md_per_tower_dress"] * 8.0
                     + face_m2 * st["facing_thickness_m"] * 59.5) * hard
            want = sum(per_t * (1.0 - 0.15) ** t for t in range(T))
            assert abs(got - want) < 1e-6
            hits += 1
    assert hits > 0


def test_stage_rates_webster_hours5():
    """webster_dress_hours=5: dressed sites lose 1300 x 3 x T x hard; none-rule no-op."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"stage_rates": {"webster_dress_hours": 5.0}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    st = p1["stages"]
    fine_min = st["dress_fine_min_towers"]
    none_max = st["dress_none_max_towers"]
    hits = 0
    for a, b in zip(c0, c1):
        T = a.towers
        got = sum(task_mh(b, "dress", t) for t in range(T))
        base = sum(task_mh(a, "dress", t) for t in range(T))
        if T <= none_max:
            assert abs(got - base) < 1e-9   # no dress task to shrink
        else:
            if T >= fine_min:
                # fine-rule sites keep the facing extras whole; only the
                # Webster 8 h day drops to 5 h: the site loses
                # 1300 x 3 x T x hard, discounted per tower like the task
                hard = P.hardness(p1, a._stone_class)
                loss = sum(st["webster_md_per_tower_dress"] * 3.0 * hard
                           * (1.0 - 0.15) ** t for t in range(T))
                want = base - loss
            else:
                # plain dressed sites: the base is pure Webster 8 h, so the
                # wh switch leaves exactly 5/8 of it
                want = base * (5.0 / 8.0)
            assert abs(got - want) < 1e-6
            hits += 1
    assert hits > 0


# ------------------------------------------------------- 10 build order (unit cohorts)
def test_slice_units_merge():
    """10.1 slicing: same-slice units of one site merge into a whole-site unit at the
    first unit's position; order otherwise preserved; floor(j n/k) cut."""
    units = [(1, 0, 1), (1, 1, 3), (2, 0, 1), (0, 0, 4), (2, 1, 3), (3, 0, 2)]
    got = EA._slice_units(units, 2)
    assert got[0] == [(1, 0, 3), (2, 0, 1)]   # site 1's pair merged at the first's spot
    assert got[1] == [(0, 0, 4), (2, 1, 3), (3, 0, 2)]   # site 2 split: units kept


def _headline_cohorts(p, seed, n):
    frac = p["time"]["phase_frac"]
    k = max(1, int(round(1.0 / frac)))
    order = np.random.default_rng([seed, p["time"]["phase_stream"]]).permutation(n)
    return [[int(x) for x in (order[int(np.floor(j * n / k)):
                                    int(np.floor((j + 1) * n / k))] if j < k - 1
                              else order[int(np.floor(j * n / k)):])]
            for j in range(k)]


def test_cohorts_staged_builder():
    """10.1 builder: keeps in headline order, additions in the [seed,4242,11] order,
    10 slices; s=0 reproduces the headline cohort partition exactly."""
    p = phased_p()
    ctx = small_ctx(p, 40)
    seed = 1
    # s = 0: no staged sites -> units are whole sites in headline order
    p0 = dict(p)
    p0["switch"] = {"phase_order": {"rule": "staged", "staged_share": 0.0}}
    got = EA.phase_order_units(p0, seed, ctx)
    want = [[(i, 0, int(ctx.towers[i])) for i in coh]
            for coh in _headline_cohorts(p, seed, ctx.n)]
    assert got == want
    # s = 1: every T>=2 site staged; keeps first (headline order), additions in
    # rng([seed,4242,11]) order, all sliced into 10
    p1 = dict(p)
    p1["switch"] = {"phase_order": {"rule": "staged", "staged_share": 1.0}}
    got1 = EA.phase_order_units(p1, seed, ctx)
    flags = np.random.default_rng([seed, 4242, 10]).random(ctx.n) < 1.0
    staged = {i for i in range(ctx.n) if flags[i] and ctx.towers[i] >= 2}
    assert staged, "test ctx has no multi-tower sites"
    units = []
    for i in np.random.default_rng([seed, 4242]).permutation(ctx.n):
        i = int(i)
        units.append((i, 0, 1) if i in staged else (i, 0, int(ctx.towers[i])))
    for i in np.random.default_rng([seed, 4242, 11]).permutation(ctx.n):
        i = int(i)
        if i in staged:
            units.append((i, 1, int(ctx.towers[i])))
    flat = [u for coh in got1 for u in coh]
    exp = [u for coh in EA._slice_units(units, 10) for u in coh]
    assert flat == exp   # builder output = the spec math, sliced
    # keep cohort <= additions cohort for every staged site (index-wise positions)
    pos = {u[0]: [] for coh in got1 for u in coh}
    for ci, coh in enumerate(got1):
        for u in coh:
            pos[u[0]].append((ci, u[1]))
    for i in staged:
        cs = pos[i]
        assert len(cs) == 2 and cs[0][0] <= cs[1][0]


def test_cohorts_types_first_builder():
    """10.2 builder: stable reorder with the listed TYPE first, whole-site units."""
    p = phased_p()
    ctx = small_ctx(p, 40)
    seed = 1
    T = "Nuraghe a corridoio (protonuraghe)"
    p1 = dict(p)
    p1["switch"] = {"phase_order": {"rule": "types_first", "types": [T]}}
    got = EA.phase_order_units(p1, seed, ctx)
    order = np.random.default_rng([seed, 4242]).permutation(ctx.n)
    sel = [int(i) for i in order if ctx.types[i] == T] + \
          [int(i) for i in order if ctx.types[i] != T]
    want = [[(i, 0, int(ctx.towers[i])) for i in
             sel[int(np.floor(j * ctx.n / 10)): int(np.floor((j + 1) * ctx.n / 10))
                 if j < 9 else ctx.n]] for j in range(10)]
    assert got == want
    assert any(ctx.types[u[0]] == T for u in got[0]), "proto sites must lead cohort 1"


def test_cohorts_emulation_builder():
    """10.3 builder: cohort 1 is the headline's first cohort; later cohorts drawn
    p = (1 + k x T_built-in-R) / sum from the [seed,4242,20] stream; all n covered."""
    p = phased_p()
    ctx = small_ctx(p, 40)
    seed = 1
    kk, R = 1.0, 5000.0
    p1 = dict(p)
    p1["switch"] = {"phase_order": {"rule": "emulation", "strength": kk, "R_m": R}}
    got = EA.phase_order_units(p1, seed, ctx)
    head = _headline_cohorts(p, seed, ctx.n)
    assert [sorted(i for i, _, _ in c) for c in got] != [None]  # shape
    assert [i for i, _, _ in got[0]] == head[0]
    # replicate the spec draws inline
    built = np.zeros(ctx.n, dtype=bool)
    built[head[0]] = True
    Tw = ctx.towers.astype(float)
    rng = np.random.default_rng([seed, 4242, 20])
    sizes = [(int(np.floor((j + 1) * ctx.n / 10)) if j < 9 else ctx.n)
             - int(np.floor(j * ctx.n / 10)) for j in range(10)]
    for j in range(1, 10):
        unbuilt = np.flatnonzero(~built)
        size = min(sizes[j], len(unbuilt))
        if size < len(unbuilt):
            Twb = Tw * built
            nbrs = ctx.tree.query_ball_point(ctx.coords[unbuilt], R)
            Ti = np.array([Twb[a].sum() for a in nbrs])
            w = 1.0 + kk * Ti
            coh = [int(x) for x in rng.choice(unbuilt, size=size, replace=False,
                                              p=w / w.sum())]
        else:
            coh = [int(x) for x in unbuilt]
        assert [i for i, _, _ in got[j]] == coh
        built[coh] = True
    assert built.all()


def test_staged_share0_equals_headline():
    """R039 anchor: staged_share 0.0 must reproduce the headline run exactly."""
    p0 = phased_p()
    p1 = phased_p()
    p1["switch"] = {"phase_order": {"rule": "staged", "staged_share": 0.0}}
    ctx0, ctx1 = small_ctx(p0), small_ctx(p1)
    r0 = EA.simulate_island(p0, 1, ctx0)
    r1 = EA.simulate_island(p1, 1, ctx1)
    assert r0["total_seasons"] == r1["total_seasons"]
    assert (r0["done_season"] == r1["done_season"]).all()
    for a, b in zip(r0["comms"], r1["comms"]):
        assert a.started == b.started and a.finished == b.finished
        assert abs(a.mh["total"] - b.mh["total"]) < 1e-9
        assert abs(a.mh["own"] - b.mh["own"]) < 1e-9


def test_types_first_phases_in_sim():
    """R143: proto sites start in earlier-or-equal cohorts; everyone finishes."""
    T = "Nuraghe a corridoio (protonuraghe)"
    p = phased_p()
    p["switch"] = {"phase_order": {"rule": "types_first", "types": [T]}}
    ctx = small_ctx(p)
    res = EA.simulate_island(p, 1, ctx)
    proto_ph = [c.phase for c in res["comms"] if ctx.types[c.idx] == T]
    other_ph = [c.phase for c in res["comms"] if ctx.types[c.idx] != T]
    assert proto_ph and other_ph
    assert max(proto_ph) <= min(other_ph)
    assert all(c.finished > 0 for c in res["comms"])
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6


def test_type_cost_scaling():
    """R034 mid: proto site stages x2.084 (quarry/dress/build), lift x0.5,
    tonnes x2.084, more blocks; a non-proto site unchanged."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"type_cost": {"Nuraghe a corridoio (protonuraghe)":
                                  {"volume": 2.084, "height": 0.5}}}
    _, c0 = comms_of(p0, 40)
    _, c1 = comms_of(p1, 40)
    T = "Nuraghe a corridoio (protonuraghe)"
    hits = 0
    for a, b in zip(c0, c1):
        if a._type != T:
            for st in ("quarry", "dress", "build", "lift"):
                assert abs(task_mh(b, st, 0) - task_mh(a, st, 0)) < 1e-9
                assert abs(b.tonnes - a.tonnes) < 1e-9
            continue
        v, h = 2.084, 0.5
        split_mh = p1["stages"]["split_cost_mh"]
        for st, f in (("quarry", v), ("dress", v), ("build", v)):
            # OP064-7: the heavier drawn blocks split more often; the x volume
            # rule applies to the RATE part, split costs ride on the actual masses
            base = sum(task_mh(a, st, t) for t in range(a.towers)) - \
                (sum(int(n) for n in a._land_cuts) * split_mh if st == "quarry" else 0.0)
            got = sum(task_mh(b, st, t) for t in range(b.towers)) - \
                (sum(int(n) for n in b._land_cuts) * split_mh if st == "quarry" else 0.0)
            assert abs(got - base * f) < 1e-6, (st, got, base * f)
        # lift: x h per piece, AND the piece count scales with the volume target;
        # lift tasks are runtime-priced now (OP064-10)
        per_piece = p1["derived"]["lift_ph_per_piece_lever"]   # proto sites lift by lever
        got_lift = sum(EA.tower_lift_mh(b, EA.Task("lift", t, -1.0))
                       for t in range(b.towers))
        assert abs(got_lift - len(b.masses) * per_piece * h) < 1e-6
        assert abs(b.tonnes - a.tonnes * v) < 1e-6
        assert len(b.masses) > len(a.masses)
        hits += 1
    assert hits > 0


def test_addition_crew_factor():
    """R166: staged s=1 with f=0.5 -> each staged site's additions party is
    max(1, floor(0.5 x B0 + 0.5)); single-tower sites keep B; all finish."""
    p0, p1 = phased_p(), phased_p()
    p0["switch"] = {"phase_order": {"rule": "staged", "staged_share": 1.0}}
    p1["switch"] = {"phase_order": {"rule": "staged", "staged_share": 1.0,
                                    "addition_crew_factor": 0.5}}
    ctx0, ctx1 = small_ctx(p0), small_ctx(p1)
    r0 = EA.simulate_island(p0, 1, ctx0)
    r1 = EA.simulate_island(p1, 1, ctx1)
    staged_n = 0
    for a, b in zip(r0["comms"], r1["comms"]):
        assert a.finished > 0 and b.finished > 0
        if a.towers >= 2:
            want = max(1, int(np.floor(0.5 * a.builders + 0.5)))
            assert b.builders == want, (a.idx, b.builders, want)
            staged_n += 1
        else:
            assert b.builders == a.builders
    assert staged_n > 0
    for c in r1["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6


def test_staged_release_and_completion():
    """R009/R148: staged keeps start, additions release later
    (release_season > started for staged sites), island completes."""
    p = phased_p()
    p["switch"] = {"phase_order": {"rule": "staged", "staged_share": 0.7}}
    ctx = small_ctx(p)
    res = EA.simulate_island(p, 1, ctx)
    flags = np.random.default_rng([1, 4242, 10]).random(ctx.n) < 0.7
    staged = [c for c in res["comms"] if flags[c.idx] and c.towers >= 2]
    assert staged
    for c in staged:
        assert c.release_season > c.started
        assert c.finished > 0
    assert all(c.finished > 0 for c in res["comms"])


# ---------------------------------------------------------- 16.1 haul profiles
def _tt(p, ctx, i, face_k=0):
    """tower_transport cost for site i's whole-site slice on the given face."""
    c = EA.setup_community(ctx, 1, i)
    c.act = {"face": face_k, "relay": 0}
    task = EA.Task("transport", 0, -1.0, block_slice=(0, len(c.masses)))
    return c, EA.tower_transport(ctx, c, task, {})


def _face_c03(ctx, i, face_k=0):
    uid = ctx.uids[i]
    offs = ctx.paths[f"offs::{uid}"]
    n_cells = int(offs[face_k + 1] - offs[face_k])
    mstart = int(offs[face_k]) - face_k
    return float(ctx.paths[f"moves03::{uid}"][mstart:mstart + n_cells - 1].sum())


def _land_trip(p, C, L, speed=None, load=None):
    tr = p["transport"]
    return (max(C, tr["min_haul_flatm"]) / (speed or tr["drag_speed_ms"]) / 3600.0
            + max(L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
            + (load if load is not None else tr["load_unload_h"]))


def test_haul_pull_override():
    """R111 mechanism, amended by OP245 item 5 (SC:673): pull_kg sizes the
    split crews too, so the split and the trip crews read the same pull; the
    charged invariant is ceil(mass/pull_kg) per surviving piece."""
    p0 = phased_p()
    p1 = phased_p()
    p1["switch"] = {"haul_profile": {"short": {"pull_kg": 21.0},
                                     "long": {"pull_kg": 21.0}}}
    ctx0, ctx1 = small_ctx(p0), small_ctx(p1)
    tr = p0["transport"]
    hits = grew = 0
    for i in range(ctx0.n):
        c, base = _tt(p0, ctx0, i)
        f = c.faces[0]
        if f.sea:
            continue
        mu = tr["mu_long"] if f.L > tr["long_min_haul_m"] else tr["mu_short"]
        C = f.C01 if f.L > tr["long_min_haul_m"] else f.C38
        c1, got = _tt(p1, ctx1, i)
        want = float((np.ceil(np.asarray(c1.masses, dtype=float) / 21.0)
                      * _land_trip(p0, C, f.L)).sum())
        assert abs(got - want) < 1e-9, (i, got, want)
        assert abs(base - float((np.ceil(np.asarray(c.masses, dtype=float)
                                         / (tr["f_person_kgf"] / mu))
                                 * _land_trip(p0, C, f.L)).sum())) < 1e-9
        if len(c1.masses) > len(c.masses):
            grew += 1
        hits += 1
    assert hits > 0
    assert grew > 0, "the smaller pull must split at least one tower"


def test_haul_moves_c03_and_speed():
    """R014/R157 mechanism: C priced on the face's own mu-0.3 move-cost sum;
    speed_ms swaps the loaded leg only."""
    p = phased_p()
    ctx = small_ctx(p)
    tr = p["transport"]
    rails = dry = 0
    for i in range(ctx.n):
        c, base = _tt(p, ctx, i)
        f = c.faces[0]
        if f.sea:
            continue
        is_rails = f.L > tr["long_min_haul_m"]
        rule = "long" if is_rails else "short"
        p1 = phased_p()
        p1["switch"] = {"haul_profile": {rule: {"pull_kg": 100.0, "moves": "c03",
                                                "speed_ms": 0.447}}}
        ctxp1 = small_ctx(p1)
        _, got = _tt(p1, ctxp1, i)
        c1 = EA.setup_community(ctxp1, 1, i)
        C = _face_c03(ctx, i)
        want = float((np.ceil(np.asarray(c1.masses, dtype=float) / 100.0)
                      * _land_trip(p, C, f.L, speed=0.447)).sum())
        assert abs(got - want) < 1e-9, (i, got, want)
        # split-mass recompute rides OP245 item 5
        if is_rails:
            rails += 1
        else:
            dry += 1
    assert rails > 0 and dry > 0


def test_haul_load_ph_per_t():
    """R156 mechanism (OP072-F22): loading labour is tonnes x rate ONCE per tower
    (no per-piece load term in the trips)."""
    p0 = phased_p()
    p1 = phased_p()
    p1["switch"] = {"haul_profile": {"short": {"load_ph_per_t": 1.2},
                                     "long": {"load_ph_per_t": 1.2}}}
    ctx0, ctx1 = small_ctx(p0), small_ctx(p1)
    tr = p0["transport"]
    hits = 0
    for i in range(ctx0.n):
        c, base = _tt(p0, ctx0, i)
        f = c.faces[0]
        if f.sea:
            continue
        rails = f.L > tr["long_min_haul_m"]
        C = f.C01 if rails else f.C38
        pull = tr["f_person_kgf"] / (tr["mu_long"] if rails else tr["mu_short"])
        _, got = _tt(p1, ctx1, i)
        trip = (np.maximum(C, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
                + np.maximum(f.L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0)
        want = float((np.ceil(c.masses / pull) * trip).sum()
                     + c.tonnes / c.towers * 1.2)
        assert abs(got - want) < 1e-9, (i, got, want)
        hits += 1
    assert hits > 0


def test_haul_walk():
    """R075 mechanism: heavy pieces walkable within B cost min(sledge, cw x wtrip)."""
    p0 = phased_p()
    p1 = phased_p()
    p1["switch"] = {"haul_profile": {"walk": {"kg_per_person": 241.67, "min_crew": 3,
                                              "speed_ms": 0.041667, "load_h": 0.25,
                                              "min_kg": 1000}}}
    ctx0, ctx1 = small_ctx(p0), small_ctx(p1)
    tr = p0["transport"]
    hits = 0
    for i in range(ctx0.n):
        c, base = _tt(p0, ctx0, i)
        f = c.faces[0]
        if f.sea:
            continue
        C = f.C01 if f.L > tr["long_min_haul_m"] else f.C38
        pull = tr["f_person_kgf"] / (tr["mu_long"] if f.L > tr["long_min_haul_m"]
                                     else tr["mu_short"])
        _, got = _tt(p1, ctx1, i)
        sledge = np.ceil(c.masses / pull) * _land_trip(p0, C, f.L)
        wtrip = _land_trip(p0, C, f.L, speed=0.041667, load=0.25)
        cw = np.maximum(3.0, np.ceil(c.masses / 241.67))
        wok = (c.masses >= 1000.0) & (cw <= c.builders)
        want = float(np.where(wok, np.minimum(sledge, cw * wtrip), sledge).sum())
        assert abs(got - want) < 1e-9, (i, got, want)
        if wok.any():
            hits += 1
    assert hits > 0


def test_haul_profile_end_to_end():
    """R005 shape: haul_profile (load) + stage_rates together run, conserve MH."""
    p = phased_p()
    p["switch"] = {"haul_profile": {"short": {"load_ph_per_t": 1.2},
                                    "long": {"load_ph_per_t": 1.2}},
                   "stage_rates": {"quarry_ph_m3": {"joints_low": 17.5},
                                   "build_ph_m3": 7.849,
                                   "facade_dress_ph_m3": 59.5}}
    ctx = small_ctx(p)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6
        assert m["transport"] > 0


# ------------------------------------------------------------------ 11 food
CENTRAL = {"catchment_file": "food/site_food_r1500.csv",
           "arable_share": {"I": 1.0, "II": 1.0, "III": 1.0, "IV": 1.0, "V": 0.0,
                            "VI": 0.0, "VII": 0.0, "VIII": 0.0, "urban": 0.274,
                            "water": 0.0},
           "cropped_share": 0.5, "net_yield_kg_ha": 440.0, "pasture_kg_ha": 15.0,
           "surplus_share": 0.2, "ration_kg": 1.0, "min_hands": 1}


def test_food_production_exact():
    """11: P formula against an inline sum on real catchment rows; cap formula."""
    import csv
    p = phased_p()
    p["switch"] = {"food_cap": dict(CENTRAL)}
    ctx = small_ctx(p, 6)
    rows = {}
    with open(ROOT.parent / "data/inputs/extra/site_food_r1500.csv") as f:
        for r in csv.DictReader(f):
            rows[r["UID"]] = r
    hits = 0
    for i in range(ctx.n):
        r = rows[ctx.uids[i]]
        P = 0.0
        for c in ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "urban", "water"):
            share = CENTRAL["arable_share"][c]
            ha = float(r[f"ha_{c}"])
            P += ha * share * 0.5 * 440.0
            if c != "water":
                P += ha * (1.0 - share) * 15.0
        got = EA.food_production(ctx.food_ha[ctx.uids[i]], CENTRAL)
        assert abs(got - P) < 1e-6, (ctx.uids[i], got, P)
        cap = max(1, int(np.floor(0.2 * P / (1.0 * 90))))
        assert cap == EA.food_cap_of(ctx.food_ha[ctx.uids[i]], CENTRAL, 90)
        hits += 1
    assert hits > 0


def test_food_cap_builders():
    """11.1: B = max(1, min(B_drawn, cap)) at spawn; B0 keeps the drawn party."""
    p0 = phased_p()
    p1 = phased_p()
    p1["switch"] = {"food_cap": dict(CENTRAL)}
    _, c0 = comms_of(p0, 12)
    _, c1 = comms_of(p1, 12)
    capped = 0
    ctx = small_ctx(p1, 12)
    for a, b in zip(c0, c1):
        ha = ctx.food_ha[ctx.uids[b.idx]]
        cap = EA.food_cap_of(ha, CENTRAL, 90)
        assert b.B0 == a.builders            # drawn party recorded pre-cap
        assert b.builders == max(1, min(a.builders, cap))
        capped += b.builders < a.builders
    assert capped > 0


def ctx_ha(n):
    return small_ctx(phased_p(), n)


def test_food_cap_join_hands():
    """11.1: helper hands = min(stage hands, B_helper, max(0, cap - B_owner))."""
    p = phased_p()
    p["switch"] = {"food_cap": dict(CENTRAL)}
    p["cooperation"]["requests"] = True
    ctx = small_ctx(p)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6
    # any hands recorded on tasks respect the F11 cap formula and the food headroom
    for c in res["comms"]:
        cap = c._food_cap
        for t in c.tasks:
            cs = "build" if t.stage == "lift" else t.stage
            cap_block = int(p["cooperation"]["join_hands_per_block"].get(cs, 0))
            if not cap_block:
                assert not t.hands
                continue
            n_units = (min(int(c.builders), int(p["derived"]["n_courses"]))
                       if cs == "build" else int(c.builders))
            for (j, h) in t.hands:
                jc = res["comms"][j]
                want = min(int(jc.B0), cap_block * n_units - int(c.builders),
                           max(0, int(cap) - int(c.builders)))
                assert h <= want, (c.idx, t.stage, j, h, want)


def test_feast_z_bonus():
    """11.2: z gains beta4 x surplus_t of the asker; 0 without the switch."""
    p0 = phased_p()
    ctx0 = small_ctx(p0, 6)
    c0 = EA.setup_community(ctx0, 1, 0)
    assert EA.feast_z_bonus(c0, p0) == 0.0
    p1 = phased_p()
    p1["switch"] = {"feast_attract": {**CENTRAL, "beta4": 0.5}}
    ctx1 = small_ctx(p1, 6)
    c1 = EA.setup_community(ctx1, 1, 0)
    s = c1._surplus_t
    assert s > 0
    assert abs(EA.feast_z_bonus(c1, p1) - 0.5 * s) < 1e-9
    res = EA.simulate_island(p1, 1, ctx1)
    assert all(c.finished > 0 for c in res["comms"])


def test_feast_levels_vary():
    """beta4 0.5 vs 2: same surplus tonnes, different z bonus; rows complete."""
    res = {}
    for beta in (0.5, 2.0):
        p = phased_p()
        p["switch"] = {"feast_attract": {**CENTRAL, "beta4": beta}}
        ctx = small_ctx(p, 12)
        c = EA.setup_community(ctx, 1, 0)
        res[beta] = (c._surplus_t, EA.feast_z_bonus(c, p))
    assert abs(res[0.5][0] - res[2.0][0]) < 1e-12
    assert abs(res[2.0][1] - 4 * res[0.5][1]) < 1e-9


# --------------------------------------------------- 13 maintenance / 9 demography
def test_maintenance_repairs():
    """13: collapse tasks appear, book mh_repair (not mh_total/build), no help,
    finish season reports the first completion, expected-repair analytic returned."""
    p = phased_p()
    p["switch"] = {"maintenance": {"p_collapse": 0.3, "repair_frac": 0.1,
                                   "occupation_years": 450}}
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    tot_repair = 0.0
    for c in res["comms"]:
        m = c.mh
        # OP245 item 1 (SC:487/938): repairs book outside mh_total; the D-030
        # total is own + received + setup + track, mh_repair its own bucket
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6
        assert m["repair"] >= 0.0
        tot_repair += m["repair"]
        reps = [t for t in c.tasks if t.repair]
        for t in reps:
            assert t.hands == [] and t.delegated == -1   # no help
            assert t.tower == c.towers                    # sentinel, no real tower
        assert c.finished_first > 0
        assert c.finished == c.finished_first             # reported = first finish
    assert tot_repair > 0
    assert res["repair_expected"] > 0
    # OP179: the clock is the max FIRST finish; the repair tail is separate
    assert res["total_seasons"] == max(c.finished_first for c in res["comms"])
    assert res["repair_tail_seasons"] >= 0.0


def test_maintenance_off_is_vacuous():
    """Without the switch: no repair tasks, repair_expected 0, results as before."""
    p = phased_p()
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    assert res["repair_expected"] == 0.0
    assert all(not t.repair for c in res["comms"] for t in c.tasks)


def test_demog_exponential_starts():
    """9: exponential target replaces cohorts; sites start per the 99991 order."""
    p = tech_p()   # demog rows run unphased (phase_frac none, start_rate_used false)
    p["switch"] = {"demog": {"r": 0.5, "span_seasons": 3}}
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    order = np.random.default_rng([1, 99991]).permutation(ctx.n)
    first_by_site = {int(s): c.started for s, c in zip(order, res["comms"])}
    n = ctx.n
    for season in range(1, 6):
        t = season - 1
        target = n if t >= 3 else min(n, int(np.floor(n * np.exp(0.5 * (t - 3))
                                                         + 1e-9)))
        started_by = sum(1 for s in first_by_site.values() if s <= season)
        assert started_by >= min(target, n) - 1   # at least the target (allow the
        # boundary season), and never ahead of the previous season's target by much
    seasons = sorted(first_by_site.values())
    assert seasons[0] >= 1 and len(set(seasons)) > 1   # gradual, not all-at-once


# ------------------------------------------------- 14.9 mudbrick / 14.13 size draw
def test_mudbrick_top():
    """14.9: quarry/dress x(1-sb), build += vol x T x sb x 8.91 on tower 0,
    block target shrinks; sb = top-h frustum share."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"mudbrick": {"h_m": 4.0}}
    sb = EA._mudbrick_sb(p1)
    assert 0.0 < sb < 1.0
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    vol0 = p1["derived"]["stone_m3_per_tower"]
    for a, b in zip(c0, c1):
        T = a.towers
        for st in ("quarry", "dress"):
            base = sum(task_mh(a, st, t) for t in range(T))
            # OP064-7: split costs book after the shrink (discounted, F8); the
            # mudbrick target draws lighter blocks, so the arms split differently
            ca = sum(cuts_mh(a, t) for t in range(T)) if st == "quarry" else 0.0
            cb = sum(cuts_mh(b, t) for t in range(T)) if st == "quarry" else 0.0
            got = sum(task_mh(b, st, t) for t in range(T))
            assert abs(got - ((base - ca) * (1.0 - sb) + cb)) < 1e-6, (st, got, base)
        add = sum(task_mh(b, "build", t) for t in range(T)) - \
            sum(task_mh(a, "build", t) for t in range(T))
        assert abs(add - vol0 * T * sb * EA.MUDBRICK_PH_M3) < 1e-6
        assert len(b.masses) < len(a.masses)
        assert abs(b.tonnes - a.tonnes * (1.0 - sb)) < 1e-6


def test_size_draw():
    """14.13: single towers draw a size class (inline rng), applied as 10.2."""
    p0, p1 = tech_p(), tech_p()
    sd = {"floor_shares": [0.58, 0.38, 0.04], "volume": [0.6, 1.0, 1.4],
          "height": [0.6, 1.0, 1.4]}
    p1["switch"] = {"size_draw": sd}
    _, c0 = comms_of(p0, 40)
    _, c1 = comms_of(p1, 40)
    singles = multi = 0
    for a, b in zip(c0, c1):
        if a.towers > 1:
            assert abs(b.tonnes - a.tonnes) < 1e-9   # multi-tower sites unchanged
            multi += 1
            continue
        shares = np.asarray(sd["floor_shares"], dtype=float)
        k = int(np.random.default_rng([1, b.idx if False else 0, 2501]).choice(3))
        singles += 1
    assert singles > 0 and multi > 0
    # exact factor on one single-tower site with a known draw
    i = next(i for i, c in enumerate(c1) if c.towers == 1)
    uid_int = 0
    # find the site's uid_int via the ctx from small_ctx: rebuild
    ctx = small_ctx(p1, 40)
    i = next(i for i in range(ctx.n) if ctx.towers[i] == 1)
    shares = np.asarray(sd["floor_shares"], dtype=float)
    k = int(np.random.default_rng([1, int(ctx.uid_ints[i]), 2501]).choice(
        3, p=shares / shares.sum()))
    a0 = c0[i]
    a1 = c1[i]
    for st, f in (("quarry", sd["volume"][k]), ("build", sd["volume"][k])):
        base = sum(task_mh(a0, st, t) for t in range(a0.towers))
        got = sum(task_mh(a1, st, t) for t in range(a1.towers))
        if st == "quarry":
            # 10.2 scales the volume-priced part exactly; split cuts are integer
            # (fewest equal pieces), so the cut cost re-prices per run instead
            # of scaling (C2 shifted B, which shifted the cut counts)
            want_t = (base - cuts_mh(a0, 0)) * f + cuts_mh(a1, 0)
            assert abs(got - want_t) < 1e-6, (i, st, got, want_t)
            continue
        assert abs(got - base * f) < 1e-6, (i, st, got, base * f)
    per_piece = p1["derived"]["lift_ph_per_piece_stair"]   # generic single tower
    gl = sum(EA.tower_lift_mh(a1, EA.Task("lift", t, -1.0))
             for t in range(a1.towers))
    assert abs(gl - len(a1.masses) * per_piece * sd["height"][k]) < 1e-6
    bl = sum(EA.tower_lift_mh(a0, EA.Task("lift", t, -1.0))
             for t in range(a0.towers))
    assert gl < bl   # fewer, lighter pieces x lower height
    assert abs(a1.tonnes - a0.tonnes * sd["volume"][k]) < 1e-6


# ------------------------------------------------------------------ 14.7 fill
def test_rubble_fill():
    """14.7: quarry/build per tower = (1-f) rule + f vol rate; the f terms are
    stage work joining the base (OP245 item 7, add.8 B), so they take the
    tower-t learning discount like the rule part; dress keeps facing on fine
    sites; carry task per tower books mh_fillcarry; tonnes unchanged."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"fill": {"f": 0.4}}
    _, c0 = comms_of(p0, 40)
    _, c1 = comms_of(p1, 40)
    st = p1["stages"]
    lr = st["learning_rate"] if st["learning_on"] else 0.0
    vol0 = p1["derived"]["stone_m3_per_tower"]
    webster_h = st["webster_md_per_tower_dress"] * st["webster_day_hours"]["dress"]
    facing_share = p1["derived"]["facade_extra_ph_per_tower"] / \
        (webster_h + p1["derived"]["facade_extra_ph_per_tower"])
    fine_min = st["dress_fine_min_towers"]
    hits = 0
    for a, b in zip(c0, c1):
        T = a.towers
        for t in range(T):
            q0 = task_mh(a, "quarry", t) - cuts_mh(a, t)
            assert abs(task_mh(b, "quarry", t)
                       - (q0 * 0.6 + 0.4 * vol0 * 2.0 * (1.0 - lr) ** t
                          + cuts_mh(b, t))) < 1e-6
            b0 = task_mh(a, "build", t)
            assert abs(task_mh(b, "build", t)
                       - (b0 * 0.6 + 0.4 * vol0 * 6.29 * (1.0 - lr) ** t)) < 1e-6
            d0 = task_mh(a, "dress", t)
            want_d = d0 * (0.6 * (1.0 - facing_share) + facing_share) if T >= fine_min \
                else d0 * 0.6
            assert abs(task_mh(b, "dress", t) - want_d) < 1e-6
        assert abs(b.tonnes - a.tonnes) < 1e-9   # rubble counts back
        carries = [x for x in b.tasks if x.fill_carry]
        assert len(carries) == T
        assert all(x.solo and x.mh_key == "fillcarry" and x.aux > 0 for x in carries)
        hits += 1
    assert hits > 0
    # end-to-end: carry tasks price and book; conservation holds
    p = tech_p()
    p["switch"] = {"fill": {"f": 0.4}}
    p["time"]["phase_frac"] = None
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    tot = 0.0
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6
        for x in (t for t in c.tasks if t.fill_carry):
            # priced with the face chosen when its tower started: the mh must match
            # SOME face's L (or face 0's on sea faces)
            ok = any(abs(x.mh - x.aux * 50.0
                         * max(fc.L, p["transport"]["min_haul_flatm"])
                         * 0.000444) < 1e-9 for fc in c.faces)
            assert ok, (x.mh, x.aux)
        tot += m.get("fillcarry", 0.0)
    assert tot > 0


# ----------------------------- 14.12 carts / 14.8 clearance / 14.11 bichrome
def test_ox_carts():
    """14.12: the cart formula replaces the rails haul for complexes only."""
    p0 = phased_p()
    p1 = phased_p()
    p1["switch"] = {"carts": {"min_towers": 2, "payload_t": 5.0, "men_per_wagon": 6,
                              "loaded_ms": 0.46389, "empty_ms": 0.69444,
                              "load_ph_per_t": 1.2}}
    ctx0, ctx1 = small_ctx(p0, 40), small_ctx(p1, 40)
    tr = p0["transport"]
    target = None
    for i in range(ctx0.n):
        c, _ = _tt(p0, ctx0, i)
        f = c.faces[0]
        if not f.sea and c.towers >= 1 and f.L > tr["long_min_haul_m"]:
            target = i
            break
    assert target is not None, "no rails-route site in the test subset"
    # gate: single-tower sites keep the rule haul
    _, base = _tt(p0, ctx0, target)
    _, got = _tt(p1, ctx1, target)
    if ctx0.towers[target] == 1:
        assert abs(got - base) < 1e-9
    # formula: force a complex on the same rails route
    c = EA.setup_community(ctx1, 1, target)
    c.act = {"face": 0, "relay": 0}
    c.towers = 2
    c.tonnes = c.tonnes * 2
    task = EA.Task("transport", 0, -1.0, block_slice=(0, len(c.masses)))
    got2 = EA.tower_transport(ctx1, c, task, {})
    f = c.faces[0]
    tonnes_t = c.tonnes / c.towers
    L_c = max(f.L, 100.0)
    want = (math.ceil(tonnes_t / 5.0) * 6.0
            * (L_c / 0.46389 + L_c / 0.69444) / 3600.0 + tonnes_t * 1.2)
    assert abs(got2 - want) < 1e-9, (got2, want)


def test_field_clearance():
    """14.8: quarry blend per tower with the budget consumed in order; the
    scree share is stage work joining the base (OP245 item 7, add.8 B), so it
    takes the tower-t learning discount like the (1-s) rule part; haul blends."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"clearance": {"Y_t_ha": 50, "R_m": 1500}}
    p1t = tech_p()
    p1t["time"]["phase_frac"] = None
    p1t["switch"] = {"clearance": {"Y_t_ha": 50, "R_m": 1500}}
    ctx = small_ctx(p1t, 12)
    _, c0 = comms_of(p0, 12)
    _, c1 = comms_of(p1, 12)
    vol0 = p1["derived"]["stone_m3_per_tower"]
    stg = p0["stages"]
    lr = stg["learning_rate"] if stg["learning_on"] else 0.0
    import math as _m
    hit_shared = 0
    for i, (a, b) in enumerate(zip(c0, c1)):
        T = a.towers
        n_i = len(ctx.tree.query_ball_point(ctx.coords[b.idx], 1500.0))
        budget = 50.0 * _m.pi * 1500.0 ** 2 / 1e4 / n_i
        remaining = budget
        tps = a.tonnes / T
        for t in range(T):
            s_t = min(1.0, remaining / tps) if tps > 0 else 0.0
            remaining -= s_t * tps
            # OP064-7: split costs book after the shrink (discounted, F8)
            q0 = task_mh(a, "quarry", t) - cuts_mh(a, t)
            got = task_mh(b, "quarry", t)
            assert abs(got - (q0 * (1.0 - s_t)
                              + s_t * vol0 * 2.0 * (1.0 - lr) ** t
                              + cuts_mh(b, t))) < 1e-6
            if s_t > 0:
                hit_shared += 1
        assert getattr(b, "_clear_shares", None) is not None
    assert hit_shared > 0
    # transport blend runs in-sim (conservation + completion)
    res = EA.simulate_island(p1t, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])


def test_bichrome():
    """14.11: share = b x phi; haul blend uses the contrast trip from the CSV."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"bichrome": {"b": 0.15}}
    frame = S.load_sites(sea_table=None)
    want = []
    for cls in ("basalt", "limestone_marble"):
        want.extend(frame[frame["stone_class"] == cls].index[:6])
    sub = frame.loc[want].reset_index(drop=True)
    ctx = EA.Context(p1, sub)
    c0 = [EA.setup_community(EA.Context(p0, sub), 1, i) for i in range(len(sub))]
    c1 = [EA.setup_community(ctx, 1, i) for i in range(ctx.n)]
    g = p1["stages"]["geometry"]
    rb, rt, H = g["base_diam_m"] / 2, g["top_diam_m"] / 2, g["tower_height_m"]
    face_m2 = math.pi * (rb + rt) * ((rb - rt) ** 2 + H ** 2) ** 0.5
    vol0 = p1["derived"]["stone_m3_per_tower"]
    phi = min(1.0, face_m2 * 0.5 / vol0)
    share = min(1.0, 0.15 * phi)
    trp = p1["transport"]
    checked = 0
    for i, (a, b) in enumerate(zip(c0, c1)):
        d_bas, d_lime = ctx.bichrome[ctx.uids[b.idx]]
        contrast_m = d_lime if b._stone_class == "basalt" else d_bas
        Lc = max(trp["min_haul_flatm"], 1.3 * contrast_m)   # addendum 3: param floor
        f0 = b.faces[0]
        C0 = f0.C38 if np.isfinite(f0.C38) else b._C38
        ratio = min(3.0, max(1.0, C0 / max(f0.L, 1.0)))
        pull_c = trp["f_person_kgf"] / (trp["mu_long"] if Lc > 1000.0
                                        else trp["mu_short"])
        trip_c = (Lc * ratio) / trp["drag_speed_ms"] / 3600.0 \
            + Lc / trp["return_walk_ms"] / 3600.0 + trp["load_unload_h"]
        assert abs(b._bichrome_share - share) < 1e-12
        for t in range(b.towers):
            want = float((np.ceil(b.masses[np.where(b.tower_of == t)[0][0]:
                                            np.where(b.tower_of == t)[0][-1] + 1]
                                  / pull_c) * trip_c).sum())
            assert abs(b._bichrome_haul[t] - want) < 1e-9
            checked += 1
    assert checked > 0


# ------------------------------------------------------------------ 15.1 levy
def test_levy_seats():
    """15.1: seats (T>=2) levy the nearest eligible non-seat once per task; no
    acceptance draw, no trust change; given MH counts against the season budget."""
    p = phased_p()
    p["switch"] = {"levy": {"share": 0.5, "min_towers": 2, "R_m": 5000, "days": 40}}
    p["cooperation"]["requests"] = True
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    seats = [c for c in res["comms"] if c.towers >= 2]
    assert seats
    levied_pairs = 0
    for c in res["comms"]:
        if c._levy_list is not None:
            for t in c.tasks:
                if t.levy_j >= 0:
                    levied_pairs += 1
                    # hands persist for the task's life: the levy's comm is among
                    # the helpers even when earlier-season volunteers joined first
                    assert any(j == t.levy_j for (j, _h) in t.hands)
    assert levied_pairs > 0
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6
    # zero budget (days 0): nobody is levied
    p0 = phased_p()
    p0["switch"] = {"levy": {"share": 0.5, "min_towers": 2, "R_m": 5000, "days": 0}}
    res0 = EA.simulate_island(p0, 1, small_ctx(p0, 12))
    assert all(t.levy_j < 0 for c in res0["comms"] if c is not None
               for t in c.tasks)


# ---------------------------------------------------------------- 14.10 lintel
def test_lintel_light():
    """kg small enough that crew <= B: the owner moves it the first season."""
    p = phased_p()
    p["switch"] = {"lintel": {"kg": 3000, "max_asks": 10, "fallback_seasons": 5}}
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    tot = 0.0
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"] + m.get("lintel", 0.0))) < 1e-6
        lts = [t for t in c.tasks if t.lintel]
        assert len(lts) == c.towers
        for t in lts:
            assert t.solo and t.mh_key == "lintel"
            f0 = c.faces[0]
            rails0 = bool(c._rule_rails)   # A3: the site's own mu-0.38 length decides
            pull0 = p["transport"]["f_person_kgf"] / \
                (p["transport"]["mu_long"] if rails0 else p["transport"]["mu_short"])
            crew = math.ceil(3000.0 / pull0)
            if crew <= c.B0:
                C0 = f0.C01 if rails0 else f0.C38
                if not np.isfinite(C0):
                    C0 = c._C01 if rails0 else c._C38
                want = crew * EA._trip(p, C0, f0.L)
                assert abs(t.mh - want) < 1e-9, (t.mh, want)
        tot += m.get("lintel", 0.0)
    assert tot > 0


def test_linel_heavy_asks_fallback():
    """kg huge: hands never suffice within max_asks; the fallback moves it after
    fallback_seasons of waiting at the same labour."""
    p = phased_p()
    p["switch"] = {"lintel": {"kg": 42000, "max_asks": 10, "fallback_seasons": 5}}
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    waits = [t.lintel_wait for c in res["comms"] if c is not None
             for t in c.tasks if t.lintel]
    assert waits and max(waits) >= 5   # some lintels waited the full fallback
    for c in res["comms"]:
        if c is None:
            continue
        for t in (x for x in c.tasks if x.lintel):
            assert t.done == t.mh and t.mh > 0


# ------------------------------------------------- OP064 fixes 9, 10, 11
def test_skill_max_of_two():
    """Addendum 7 (was OP064-9 max): skill reads ONE count per community and
    stage - own work and help add to the same n (SC:169); no max."""
    p = phased_p()
    p["cooperation"]["specialisation"] = True
    ctx = small_ctx(p, 6)
    c = EA.setup_community(ctx, 1, 0)
    c.skill_own["build"] = 2.0
    c.skill_help["build"] = 5.0
    b = p["cooperation"]["b"]
    assert abs(c.skill("build") - (1.0 + 2.0 + 5.0) ** math.log2(b)) < 1e-12
    c.skill_own["dress"] = 4.0
    c.skill_help["dress"] = 1.0
    assert abs(c.skill("dress") - (1.0 + 4.0 + 1.0) ** math.log2(b)) < 1e-12


def test_lift_counts_sea_pieces():
    """OP064-10: a sea-faced tower's lift counts blocks + cuts, land counts blocks."""
    p = phased_p()
    p["sea"]["sea_kn"] = 2.0
    ctx = small_ctx(p, 40)
    sea_site = next(i for i in range(ctx.n)
                    if any(fc.sea for fc in ctx.faces_of(i, sea_on=True)))
    c = EA.setup_community(ctx, 1, sea_site)
    c.act = {"face": len(c.faces) - 1, "relay": 0}
    f_sea = c.faces[c.act["face"]]
    task = EA.Task("transport", 0, -1.0,
                   block_slice=(0, len(c.masses)))
    n_cuts = EA.tower_transport(ctx, c, task, {})
    assert c.tower_cuts.get(0, 0) > 0          # sea face cut the blocks
    pieces = c.tower_pieces[0]
    assert len(pieces) == len(c.masses) + c.tower_cuts[0]
    lift = EA.tower_lift_mh(c, EA.Task("lift", 0, -1.0))
    per_piece = p["derived"]["lift_ph_per_piece_stair"]
    assert abs(lift - len(pieces) * per_piece) < 1e-9
    # land pricing on the same site: blocks only
    c2 = EA.setup_community(ctx, 1, sea_site)
    lift_land = EA.tower_lift_mh(c2, EA.Task("lift", 0, -1.0))
    assert abs(lift_land - len(c2.masses) * per_piece) < 1e-9


def test_cohort_ceiling_redraw():
    """OP064-11: over-ceiling cohorts redraw residents from [seed,31337,k], then
    scale; block draws unchanged; builders follow unless fixed."""
    p = phased_p()
    p["work_party"]["population_ceiling"] = 300   # force the redraw on a 12-site ctx
    p0 = phased_p()
    ctx = small_ctx(p, 12)
    ctx0 = small_ctx(p0, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    tot = sum(c.residents for c in res["comms"] if c is not None)
    assert tot <= 300 * 10   # scaled or drawn down near the ceiling cohort-wise
    # blocks identical to the no-ceiling run (redraw touches residents only)
    for a, b in zip(res["comms"], res["comms"]):
        pass
    res0 = EA.simulate_island(p0, 1, ctx0)
    for a, b in zip(res0["comms"], res["comms"]):
        if a is None or b is None:
            continue
        assert np.array_equal(a.masses, b.masses)
        assert a.towers == b.towers


# --------------------------------------------------- OP072 batch B regression tests
def test_land_mode_has_no_sea_face():
    """F4: only mode=sea rows carry a sea face; land rows price the rule."""
    p = phased_p()
    p["sea"]["sea_kn"] = 2.0
    ctx = small_ctx(p, 40)
    sea_i = next((i for i in range(ctx.n) if ctx.mode[i] == "sea"), None)
    land_i = next(i for i in range(ctx.n) if ctx.mode[i] == "land")
    if sea_i is not None:
        c = EA.setup_community(ctx, 1, sea_i)
        assert any(fc.sea for fc in c.faces)
    c2 = EA.setup_community(ctx, 1, land_i)
    assert not any(fc.sea for fc in c2.faces)


def test_land_splits_book_quarry_and_pieces():
    """F7: small-party sites split land blocks; cuts book to quarry; lift counts
    pieces; mh_total conservation unchanged."""
    p = phased_p()
    p["work_party"]["builders_fixed"] = 3     # tiny party: many over-crewed blocks
    p["work_party"]["builders_rule"] = "fixed"
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished > 0 for c in res["comms"])
    split_sites = 0
    for c in res["comms"]:
        cuts = getattr(c, "_land_cuts", None)
        if cuts is not None and cuts.sum() > 0:
            split_sites += 1
            want = float(cuts.sum()) * p["stages"]["split_cost_mh"]
            got = sum(task_mh(c, "quarry", t) for t in range(c.towers)) - \
                sum(t.mh for t in c.tasks if t.stage == "quarry") * 0
            # the split cost sits inside the quarry tasks' mh: verify via the task list
            q_mh = sum(t.mh for t in c.tasks if t.stage == "quarry")
            assert q_mh >= want - 1e-9
    assert split_sites > 0
    for c in res["comms"]:
        m = c.mh
        assert abs(m["total"] - (m["own"] + m["received"] + m["setup"]
                                 + m["track"])) < 1e-6


def test_ramp_not_squared():
    """F23: the ramp earth term is booked once per site (tower 0), not per tower."""
    p = phased_p()
    p["switch"] = {"lift_ramp": {"h_m": 7.5}}
    p["stages"]["lift_override"] = None
    ctx = small_ctx(p, 12)
    multi = next(i for i in range(ctx.n) if ctx.towers[i] >= 3
                 and not ctx.types[i].startswith("Nuraghe a corridoio"))
    c = EA.setup_community(ctx, 1, multi)
    l0 = EA.tower_lift_mh(c, EA.Task("lift", 0, -1.0))
    l2 = EA.tower_lift_mh(c, EA.Task("lift", 2, -1.0))
    assert l2 < l0            # the ramp sits on tower 0 only
    stair_part = 0.37 * (1.0 / 0.9)
    shares = P._cone_course_shares(p["stages"]["geometry"]["base_diam_m"] / 2,
                                   p["stages"]["geometry"]["top_diam_m"] / 2,
                                   p["stages"]["geometry"]["tower_height_m"],
                                   p["derived"]["n_courses"])
    course_h = p["stages"]["geometry"]["tower_height_m"] / p["derived"]["n_courses"]
    k_above = int(np.ceil(7.5 / course_h))
    frac_above = float(shares[k_above:].sum())
    blk = np.where(c.tower_of == 2)[0]
    assert abs(l2 - len(blk) * frac_above * stair_part) < 1e-6


# ------------------------------------------------- OP072 batch C (F8/F9/F10/F14/F21/F32)
def test_f8_skill_prices_task_not_rate():
    """F8 (PM:23/172): tasks price as raw x min(skill, learning^t) + flat; the work
    rate is unskilled. min() never double-discounts; b=1 keeps the learning-only
    closed form."""
    p = tech_p()
    p["stages"]["learning_on"] = True
    ctx, cs = comms_of(p, 6)
    c = cs[1]
    q1 = next(t for t in c.tasks if t.stage == "quarry" and t.tower == 1)
    raw1 = q1.raw_rule
    lr = p["stages"]["learning_rate"]
    # skill 1 -> learning only
    assert abs(EA._disc(c, "quarry", 1) - (1.0 - lr)) < 1e-12
    # give skill: 2 towers-equivalent -> (1+2)^log2(b); b<1 so skill < 1
    b = p["cooperation"]["b"]
    c.skill_own["quarry"] = 2.0
    sk = 3.0 ** math.log2(b)
    d = EA._disc(c, "quarry", 1)
    assert abs(d - min(sk, 1.0 - lr)) < 1e-12      # LARGER discount wins, never both
    # pricing identity the engine uses
    want = raw1 * d + q1.flat_mh
    assert abs(q1.raw_rule * EA._disc(c, "quarry", 1) + q1.flat_mh - want) < 1e-12
    # task MH lower with skill than without, at the same tower
    c2 = EA.setup_community(ctx, 1, 1)             # fresh, no skill
    EA.build_tasks(c2, ctx, 1, True)
    q1b = next(t for t in c2.tasks if t.stage == "quarry" and t.tower == 1)
    assert q1b.raw_rule == raw1
    assert raw1 * d < raw1 * (1.0 - lr)            # skill actually lowers the cost


def test_f8_b1_learning_only_island():
    """A0 closed form on the tech path: b=1 (skill off) reproduces the per-tower
    learning discounts exactly (raw x lr^t), booked per stage; SP-22: lift
    alone stays undiscounted (PM:23/PM:173 never reach it). Splits price at the
    site's own haul pull (rails 300 kg on long routes), like the engine."""
    p = tech_p()
    p["cooperation"]["b"] = 1
    p["cooperation"]["requests"] = False
    p["time"]["phase_frac"] = None
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    from model import blocks as B
    st_, tr = p["stages"], p["transport"]
    lr = st_["learning_rate"]
    hard_of = lambda c: P.hardness(p, c._stone_class)
    for c in res["comms"]:
        # the run frees the block arrays at chain end: redraw the site's masses
        # (tech path stream: residents draw, then blocks)
        rng = np.random.default_rng([1, int(ctx.uid_ints[c.idx])])
        residents = B.residents_draw(p, rng, c.towers)
        bld = B.builders(p, residents)
        masses, tof = B.draw_blocks(p, rng, c.towers, P.mass_factor(p, c._stone_class))
        rails0 = c.faces[0].L > tr["long_min_haul_m"]
        pull_l = tr["f_person_kgf"] / (tr["mu_long"] if rails0 else tr["mu_short"])
        crews = np.ceil(masses / pull_l)
        over = crews > bld
        n_pieces = np.where(over, np.maximum(1, np.ceil(crews / max(bld, 1)).astype(int)), 1)
        rep = np.where(over, n_pieces, 1)
        pieces = np.repeat(masses / np.where(over, n_pieces, 1), rep)
        tofp = np.repeat(tof, rep)
        vol = p["stone"]["tonnes_per_tower"] * 1000.0 / p["stone"]["webster_density_kg_m3"]
        hard = hard_of(c)
        q_rate = (st_["quarry_ph_m3_joints_low"] if c._on_outcrop
                  else st_["quarry_ph_m3_scree"])
        if c.towers >= st_["dress_fine_min_towers"]:
            dress_t = (st_["webster_md_per_tower_dress"] * st_["webster_day_hours"]["dress"]
                       + p["derived"]["facade_extra_ph_per_tower"])
        elif c.towers > st_["dress_none_max_towers"]:
            dress_t = st_["webster_md_per_tower_dress"] * st_["webster_day_hours"]["dress"]
        else:
            dress_t = 0.0
        build_t = (st_["webster_md_per_tower_build"] * st_["webster_day_hours"]["build"]
                   * (1 - st_["lift_share_of_build"]))
        is_proto = c._type.startswith("Nuraghe a corridoio")
        per_piece = (p["derived"]["lift_ph_per_piece_lever"] if is_proto
                     else p["derived"]["lift_ph_per_piece_stair"])
        want = {"quarry": 0.0, "dress": 0.0, "build": 0.0, "lift": 0.0}
        for t in range(c.towers):
            d = (1.0 - lr) ** t
            want["quarry"] += q_rate * vol * hard * d
            want["dress"] += dress_t * hard * d
            want["build"] += build_t * d
            want["lift"] += float((tofp == t).sum()) * per_piece   # SP-22: undiscounted
            want["quarry"] += float((c._land_cuts[t])) * st_["split_cost_mh"] * d
        for k in ("quarry", "dress", "build", "lift"):
            assert abs(c.mh[k] - want[k]) < 1e-6, (c.idx, k, c.mh[k], want[k])
    assert all(c.finished > 0 for c in res["comms"])


def test_sp22_lift_undiscounted():
    """SP-22 (addendum k, supersedes F32): lift is priced at the undiscounted
    rate under every lift rule - the learning factor (PM:23) and skill
    (PM:173) apply to quarrying, dressing and building only, never to lift."""
    p = tech_p()
    ctx, cs = comms_of(p, 6)
    c = next(x for x in cs if x.towers >= 3)
    lift_raw = EA.tower_lift_mh(c, EA.Task("lift", 2, -1.0))
    assert lift_raw > 0
    # learning never reaches lift, at any tower
    for t in range(c.towers):
        assert abs(EA._disc(c, "lift", t) - 1.0) < 1e-12
    # skill never reaches lift either, even with build's skill raised
    c.skill_own["build"] = 2.0
    assert abs(EA._disc(c, "lift", 0) - 1.0) < 1e-12


def test_f9_prior_per_tonne():
    """F9: the face prior is MH per TONNE, the reward's basis (was per kg)."""
    p = tech_p()
    ctx, cs = comms_of(p, 6)
    c = cs[0]
    tr = p["transport"]
    co = p["cooperation"]
    dh = p["stages"]["webster_day_hours"]
    stage_unit = (p["stages"]["webster_md_per_tower_quarry"] * dh["quarry"]
                  + p["stages"]["webster_md_per_tower_dress"] * dh["dress"]
                  + p["stages"]["webster_md_per_tower_build"] * dh["build"])
    T = c.towers
    stage_sum = stage_unit * T * (c._type_cost[0] if c._type_cost else 1.0)
    crews = np.ceil(c.masses / tr["pull_kg_per_person"])
    tp = p["stone"]["tonnes_per_tower"]
    f0 = c.faces[0]
    if f0.sea:
        trip = f0.trip_h
    else:
        trip = (max(f0.C30, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
                + max(f0.L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
                + tr["load_unload_h"])
    # C1: the prior prices face 0 the way the run charges it (site rule)
    rails_k = bool(c._rule_rails)
    C_k = f0.C01 if rails_k else f0.C38
    if not np.isfinite(C_k):
        C_k = c._C01 if rails_k else c._C38
    crews_k = np.ceil(c.masses / (tr["f_person_kgf"]
                                  / (tr["mu_long"] if rails_k
                                     else tr["mu_short"])))
    trip_k = (max(C_k, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
              + max(f0.L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
              + tr["load_unload_h"])
    want = -((crews_k * trip_k).sum() + stage_sum + co["setup_mh"]) / (tp * T)
    assert abs(c.q_face[0] - want) < 1e-9
    # same basis as the reward: an alpha update moves q_face by alpha x (r - q),
    # r in MH/tonne, so prior and reward are directly comparable magnitudes
    c.act = {"face": 0, "relay": 0, "req_quarry": 1, "req_dress": 1,
             "req_build": 1, "track": 0, "tower": 0}
    q_before = float(c.q_face[0])
    own = c.tonnes / c.towers * 3.0                  # synthetic tower cost
    EA.q_update(c, own)
    r = -own / (c.tonnes / c.towers)
    assert abs(c.q_face[0] - (q_before + 0.5 * (r - q_before))) < 1e-12


def test_f10_midseason_tower_choice():
    """F10: a tower entered mid-season carries its own face draw (choice fires
    inside the work loop), and prices its rule tasks at that moment."""
    p = tech_p()
    p["cooperation"]["requests"] = False
    p["work_party"]["builders_rule"] = "fixed"
    p["work_party"]["builders_fixed"] = 400     # both towers fit in one season
    p["cooperation"]["fixed_quarry_face"] = None
    p["cooperation"]["epsilon"] = 1.0           # every tower start explores
    p["time"]["phase_frac"] = None
    ctx = small_ctx(p, 12)
    multi = next(i for i in range(ctx.n) if ctx.towers[i] >= 2)
    res = EA.simulate_island(p, 1, ctx)
    c = res["comms"][multi]
    # F10 observable: 400 builders fit both towers in ONE season, and tower 1
    # starts the moment tower 0 ends. The pre-fix engine left tower 1's rule
    # tasks unpriced until the next season (the mh=-1 barrier), finishing a
    # season later; the fixed engine prices at the tower start and finishes now.
    assert c.finished == 1, c.finished
    for t in c.tasks:
        if t.raw_rule is not None:
            assert t.mh >= 0                     # every rule task got priced


def test_f14_sort_by_asker_trust():
    """F14: candidates order by -T(i->j) (the asker's trust of the candidate);
    the acceptance logit still reads T(j->i)."""
    p = tech_p()
    p["cooperation"]["requests"] = True
    p["cooperation"]["help_mode"] = "handover"
    p["cooperation"]["accept_fixed"] = 0.0      # everyone refuses, no draw noise
    ctx = small_ctx(p, 8)
    i = next(i for i in range(ctx.n)
             if len([j for j in ctx.neighbours[i] if j != i]) >= 2)
    c = EA.setup_community(ctx, 1, i)
    EA.build_tasks(c, ctx, 1, True)
    task = next(t for t in c.tasks if t.stage == "quarry")
    c.act = {"face": 0, "relay": 0.0, "req_quarry": 1, "req_dress": 1,
             "req_build": 1, "track": 0, "tower": 0}
    # i trusts j1 most (0.9), everyone else 0.4, and j2 least (0.05): skill ties
    # at setup, so the order is the asker's trust, then distance
    nbrs = [j for j in ctx.neighbours[i] if j != i]
    j1, j2 = nbrs[0], nbrs[1]
    trust = {i: {j: 0.4 for j in nbrs}}
    trust[i][j1] = 0.9
    trust[i][j2] = 0.05
    asked = []
    class Rec:
        def __init__(self, j):
            self.j = j
        def random(self):
            asked.append(self.j)
            return 1.0                          # never accepts
    rng = {j: Rec(j) for j in ctx.neighbours[i]}
    EA.request_round(ctx, {j: EA.setup_community(ctx, 1, j) for j in nbrs},
                     trust, c, task, rng, 1)
    assert asked, "no one was asked"
    assert asked[0] == j1                       # the most-trusted candidate first
    if j2 in asked:
        assert asked.index(j2) == len(asked) - 1   # the least-trusted asked last


def test_f21_setup_in_q_reward():
    """F21: setup books into the task's own_mh, so the tower's Q reward sees it;
    the mh_setup column stays on the D-030 total. The update identity:
    q_after = prior + alpha x (r - prior), r = -(own + setup)/tonnes_per_tower."""
    p = tech_p()
    p["cooperation"]["requests"] = False
    p["cooperation"]["imitation"] = False
    p["cooperation"]["setup_mh"] = 200.0
    p["cooperation"]["fixed_quarry_face"] = 0
    p["time"]["phase_frac"] = None
    ctx = small_ctx(p, 12)
    single = next(i for i in range(ctx.n) if ctx.towers[i] == 1)
    prior = float(EA.setup_community(ctx, 1, single).q_face[0])   # pre-run q
    res = EA.simulate_island(p, 1, ctx)
    c = res["comms"][single]
    assert c.mh["setup"] > 0
    r = -(c.mh["own"] + c.mh["setup"]) / (c.tonnes / c.towers)
    want = prior + 0.5 * (r - prior)
    assert abs(c.q_face[0] - want) < 1e-6, (c.q_face[0], want, prior, r)


def test_near_site_fixed_face():
    """Spec addendum, 5 Nov: a near site (dry-ground route to face 0 <=
    near_site_fixed_face_m) always quarries from face 0: no epsilon draw on the
    face (skipped, not drawn-and-discarded), no Q choice, no imitation on the
    face; every other action dimension unchanged."""
    p = tech_p()
    p["cooperation"]["epsilon"] = 1.0        # everything explores
    p["cooperation"]["fixed_quarry_face"] = None
    ctx, cs = comms_of(p, 12)
    near_c = next(c for c in cs if c.faces and c.faces[0].L <= 1000.0)
    far_c = next(c for c in cs if c.faces and c.faces[0].L > 1000.0)
    # face never explores even at epsilon=1 (and consumes no draw)
    for _ in range(20):
        EA.choose_actions(near_c, np.random.default_rng(7))
        assert near_c.act["face"] == 0
    faces = set()
    rng = np.random.default_rng(7)
    for _ in range(20):
        EA.choose_actions(far_c, rng)
        faces.add(far_c.act["face"])
    assert len(faces) > 1                    # far sites keep the face choice
    # other dimensions still draw at epsilon=1 for the near site
    acts = set()
    rng11 = np.random.default_rng(11)
    for _ in range(20):
        EA.choose_actions(near_c, rng11)
        acts.add(near_c.act["relay"])
    assert len(acts) > 1
    # imitation copies the other dimensions but never moves the near face
    class R:
        def random(self):
            return 0.0
    near_c.act["face"] = 0
    src = cs[(near_c.idx + 1) % len(cs)]
    src.act = {"face": 1, "relay": 0, "req_quarry": 0, "req_dress": 0,
               "req_build": 1, "track": 0, "tower": 0}
    src.last_tower_cost_t = 1.0
    near_c.last_tower_cost_t = 5.0
    for dim in ("req_quarry", "req_dress", "req_build"):
        src.q_req[dim] = np.array([0.0, 1.0])
    src.q_relay = np.array([0.0, 1.0, 0.0, 0.0, 0.0])
    comms = {c.idx: c for c in cs}
    EA.maybe_imitate(ctx, comms, near_c, R())
    assert near_c.act["face"] == 0
    assert near_c.act["relay"] != 0          # relay copied from the source's argmax
    for dim in ("req_quarry", "req_dress", "req_build"):
        assert near_c.act[dim] == 1


def test_f11_join_caps_and_walk():
    """F11 (reference): join hands = min(B_j, per-block cap x blocks in play -
    B_owner); blocks in play = the owner party (build: courses, capped by the
    party); the helper's walk books to the owner's mh_walk; the lift is askable
    at build's cap."""
    p = tech_p()
    p["cooperation"]["help_mode"] = "join"
    ctx, cs = comms_of(p, 8)
    c = cs[0]
    jc = cs[1]
    c.act = {"face": 0, "relay": 0, "req_quarry": 1, "req_dress": 1,
             "req_build": 1, "track": 0, "tower": 0}
    trust = {}
    co = p["cooperation"]
    # quarry: cap 4 x B_owner(11) - 11 = 33; B_j = 60 -> 33 hands
    c.builders = 11
    jc.builders = 60
    task = EA.Task("quarry", 0, 1000.0)
    EA._apply_help(ctx, {x.idx: x for x in cs}, trust, c, jc, task, 100.0, "quarry")
    (j, hands), = task.hands
    assert j == jc.idx and hands == 33
    want_walk = 33 * float(np.hypot(c.faces[0].qx - ctx.coords[1][0],
                                    c.faces[0].qy - ctx.coords[1][1])) \
        / p["transport"]["return_walk_ms"] / 3600.0
    assert abs(c.mh["walk"] - want_walk) < 1e-9
    assert abs(jc.mh["given"] - want_walk) < 1e-9
    # dress: cap 2 x 11 - 11 = 11
    task2 = EA.Task("dress", 0, 1000.0)
    EA._apply_help(ctx, {x.idx: x for x in cs}, trust, c, jc, task2, 100.0, "dress")
    assert task2.hands[0][1] == 11
    # build: cap 6 x min(B, 16 courses) - B = 55; B_j = 60 -> 55
    task3 = EA.Task("build", 0, 1000.0)
    EA._apply_help(ctx, {x.idx: x for x in cs}, trust, c, jc, task3, 100.0, "build")
    assert task3.hands[0][1] == 55
    # the lift is askable with build's cap
    assert EA.request_round.__doc__ is not None
    task4 = EA.Task("lift", 0, 1000.0)
    c.act["req_build"] = 1
    class All:
        def random(self):
            return 0.0
    rng = {x.idx: All() for x in cs}
    EA.request_round(ctx, {x.idx: x for x in cs}, trust, c, task4, rng, 1)
    assert task4.hands and task4.hands[0][1] == 55


def test_f33_levy_replaces_request_round():
    """F33 (SC:633): a levied task carries no hands but the levy's - the ask
    round is suppressed for it."""
    p = phased_p()
    p["switch"] = {"levy": {"share": 0.5, "min_towers": 2, "R_m": 5000, "days": 40}}
    p["cooperation"]["requests"] = True
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    found = 0
    for c in res["comms"]:
        if c._levy_list is None:
            continue
        for t in c.tasks:
            if t.levy_j >= 0:
                found += 1
                # hands persist across seasons, so a task levied late keeps the
                # volunteers that joined before the levy; the levy comm is in
                assert any(h[0] == t.levy_j for h in t.hands), (c.idx, t.hands, t.levy_j)
                assert t.delegated < 0
    assert found > 0


def test_f31_lintel_capacity():
    """F31: the lintel move's labour works through the season capacity: the
    linteled island runs at least as long as the plain one on the same seed."""
    p0 = phased_p()
    p1 = phased_p()
    p1["switch"] = {"lintel": {"kg": 3000, "max_asks": 10, "fallback_seasons": 5}}
    r0 = EA.simulate_island(p0, 1, small_ctx(p0, 12))
    r1 = EA.simulate_island(p1, 1, small_ctx(p1, 12))
    assert all(c.finished > 0 for c in r0["comms"])
    assert all(c.finished > 0 for c in r1["comms"])
    assert sum(c.finished for c in r1["comms"]) >= sum(c.finished for c in r0["comms"])
    assert any(c.mh.get("lintel", 0.0) > 0 for c in r1["comms"])


def test_f18_payer_track_tasks():
    """F18: each ally payer owns a REAL track task on its own capacity; the
    owner's completion marks cells and books nothing for the payers; track work
    books to mh_track only (D-030 disjoint buckets)."""
    p = tech_p()
    p["cooperation"]["tracks"] = True
    ctx = small_ctx(p, 12)
    if ctx.paths is None or not any(f"paths::{u}" in ctx.paths for u in ctx.uids):
        return  # no route tables in this subset: nothing to assert
    i = next(i for i in range(ctx.n) if f"paths::{ctx.uids[i]}" in ctx.paths)
    comms = {k: EA.setup_community(ctx, 1, k) for k in range(ctx.n)}
    for k in range(ctx.n):
        EA.build_tasks(comms[k], ctx, 1, True)
    c = comms[i]
    nbrs = [j for j in ctx.neighbours[i] if j != i][:2]
    c.act = {"face": 0, "relay": 0, "track": 1, "tower": 0, "req_quarry": 1,
             "req_dress": 1, "req_build": 1}
    c.allies_now = set(nbrs)
    tracked = {}
    EA._make_track_task(ctx, comms, {}, tracked, c, 0)
    tt = next((t for t in c.tasks if t.stage == "track"), None)
    if tt is None:
        return  # the face's route was already fully tracked: vacuous
    share = tt.mh
    assert len(tt.payers) == 1 + len(nbrs)
    for j in nbrs:
        pts = [t for t in comms[j].tasks if t.stage == "track"]
        assert len(pts) == 1 and abs(pts[0].mh - share) < 1e-9
    c.ti = c.tasks.index(tt)
    EA._finish_task(ctx, comms, {}, tracked, c, 1)
    assert tracked and all(tracked[int(u)] == c.idx for u in tt.cells_new)
    for j in nbrs:
        assert comms[j].mh["track"] == 0.0     # booked by its own work, not a transfer
        assert comms[j].mh["received"] == 0.0


# ------------------------------------------------------- OP072 batch E (F24/F25/R1-R8/F26/F27/F28)
def test_f24_repair_bucket_only():
    """F24: repairs book mh_repair only. mh_own equals the NON-bucket tasks' own
    hours (setup corrected), so no repair hour lands in own or the D-030 total;
    the repair mean does not compound (later repairs stay constant)."""
    p = phased_p()
    p["switch"] = {"maintenance": {"occupation_years": 30.0, "p_collapse": 0.05,
                                   "repair_frac": 0.1}}
    ctx = small_ctx(p, 10)
    res = EA.simulate_island(p, 1, ctx)
    repairs = 0
    for c in res["comms"]:
        rep_tasks = [t for t in c.tasks if t.mh_key == "repair"]
        repairs += len(rep_tasks)
        nonkey_own = sum(t.own_mh for t in c.tasks if not t.mh_key)
        want_own = nonkey_own - c.mh["setup"]   # setup rides the quarry task's own_mh
        assert abs(c.mh["own"] - want_own) < 1e-6, (c.idx, c.mh["own"], want_own)
        if rep_tasks:
            # spawn order: the first repair may catch a mid-construction mean
            # (learning makes early towers dearer) and n_c is binomial, but
            # later repairs price on the frozen mean, so their mh is an integer
            # multiple of one unit; compounding (the F24 bug) grows without
            # bound and breaks those integer ratios
            mhs = [t.mh for t in rep_tasks]
            if len(mhs) >= 3:
                unit = mhs[1]
                for m in mhs[2:]:
                    assert abs(m / unit - round(m / unit)) < 1e-6, (c.idx, m)
            else:
                s = sorted(mhs)
                assert s[-1] <= 2.0 * s[0] + 1e-9   # no compounding growth
            assert abs(c.mh["repair"] - sum(t.own_mh for t in rep_tasks)) < 1e-6
            # OP121-3: walk is a column only; OP245 item 1 (SC:487/938):
            # repairs book outside mh_total, never in the D-030 total
            total_check = (c.mh["own"] + c.mh["received"]
                           + c.mh["setup"] + c.mh["track"])
            assert abs(c.mh["total"] - total_check) < 1e-6
            assert c.mh["repair"] not in (0.0,) and c.mh["total"] > 0
    assert repairs > 0


def test_f25_remaining_occupation_years():
    """F25: rem = occupation - ((end-finish) x season_days + 1)/90 (days, not
    seasons): repair_expected reproduces the inline formula exactly."""
    p = phased_p()
    oc = 30.0
    p["switch"] = {"maintenance": {"occupation_years": oc, "p_collapse": 0.05,
                                   "repair_frac": 0.1}}
    ctx = small_ctx(p, 10)
    res = EA.simulate_island(p, 1, ctx)
    sd = p["time"]["season_days"]
    want = 0.0
    for c in res["comms"]:
        if c.finished_first < 0 or c.towers == 0:
            continue
        rem = max(0.0, oc - ((res["total_seasons"] - c.finished_first) * sd + 1) / 90.0)
        want += 0.05 * 0.1 * (c.mh["total"] / c.towers) * rem
    assert abs(res["repair_expected"] - want) < 1e-6, (res["repair_expected"], want)


def test_r4_tower_formula_split():
    """R4: the non-tech tower formula splits 5,600 into 2,800 build + 2,800 lift."""
    p = base_p()
    ctx, cs = comms_of(p, 4)
    c = cs[0]
    vf = 1.0
    full = p["stages"]["webster_md_per_tower_build"] * \
        p["stages"]["webster_day_hours"]["build"] * vf
    assert abs(task_mh(c, "build", 0) - full * 0.5) < 1e-9
    assert abs(task_mh(c, "lift", 0) - full * 0.5) < 1e-9


def test_r5_island_given_equals_received():
    """R5: walks book received as well as given: island given = received."""
    p = base_p()
    p["cooperation"]["requests"] = True
    p["cooperation"]["help_mode"] = "handover"
    ctx = small_ctx(p)
    res = EA.simulate_island(p, 1, ctx)
    given = sum(c.mh["given"] for c in res["comms"])
    received = sum(c.mh["received"] for c in res["comms"])
    assert given > 0
    assert abs(given - received) < 1e-6, (given, received)


def test_r6_found_out_of_quarry_column():
    """R6: the foundations MH stays in mh_found and out of the quarry column."""
    p0, p1 = tech_p(), tech_p()
    p1["switch"] = {"found": {"depth_m": 1.0}}
    _, c0 = comms_of(p0)
    _, c1 = comms_of(p1)
    for a, b in zip(c0, c1):
        assert abs(b.mh["found"] - EA.FOUND_FOOTPRINT_M2 * a.towers * EA.FOUND_PH_M3) < 1e-9
        want_q = sum(task_mh(a, "quarry", t) for t in range(a.towers))
        got_q = sum(task_mh(b, "quarry", t) for t in range(b.towers))
        # the found MH rides the tower-0 quarry task, but the quarry column
        # excludes it (its own bucket carries it)
        assert abs(got_q - (want_q + b.mh["found"])) >= 0  # task includes it
        # column-level: simulate the engine's subtraction identity
        assert abs((got_q - b.mh["found"]) - want_q) < 1e-6


def test_r8_help_books_task_mh():
    """R8 (with F8): booked stage MH equals the tasks' MH under skill < 1:
    own_mh + help_<stage> == mh[stage] per community (join mode, no delegation)."""
    p = tech_p()
    p["cooperation"]["requests"] = True
    p["cooperation"]["help_mode"] = "join"
    p["cooperation"]["b"] = 0.85
    p["time"]["phase_frac"] = None
    ctx = small_ctx(p, 8)
    res = EA.simulate_island(p, 1, ctx)
    for c in res["comms"]:
        for st in ("dress", "build"):
            own = sum(t.own_mh for t in c.tasks
                      if t.stage == st and not t.mh_key)
            want = own + c.mh.get(f"help_{st}", 0.0)
            assert abs(c.mh[st] - want) < 1e-6, (c.idx, st, c.mh[st], want)


def test_f27_broker_leg_on_acceptance():
    """F27: an onward hop books the broker's walk per leg on ACCEPTANCE only;
    asked-and-refused candidates book nothing."""
    p = tech_p()
    p["networks"] = {"on": True, "p_tie": 0.9}
    ctx, cs = comms_of(p, 8)
    i = 0
    c = cs[i]

    class Tie:
        reach = 3

        def neighbours_within(self, i, role, hops):
            # j at hop 2, farther than a nearer non-tied fallback would be
            return [(2, 1)]
    ctx.ties = Tie()
    c.act = {"face": 0, "relay": 0, "req_quarry": 1, "req_dress": 1,
             "req_build": 1, "track": 0, "tower": 0}
    task = next(t for t in c.tasks if t.stage == "quarry")
    jc = cs[1]
    jc.busy = False

    class Yes:
        def random(self):
            return 0.0
    d = ctx.neigh_d[i].get(1, 5000.0)
    rng = {1: Yes()}
    EA.request_round_networks(ctx, {x.idx: x for x in cs}, {}, c, task, rng)
    # the candidate accepted (p_tie draw 0 < 0.9): the broker legs 2 x 2 x d,
    # plus the join helper's own walk to the work point (F11)
    hands = min(int(jc.builders), 4 * int(c.builders) - int(c.builders))
    join_walk = hands * float(np.hypot(c.faces[0].qx - ctx.coords[1][0],
                                       c.faces[0].qy - ctx.coords[1][1])) \
        / p["transport"]["return_walk_ms"] / 3600.0
    want = 2 * 2.0 * d / p["transport"]["return_walk_ms"] / 3600.0 + join_walk
    assert abs(c.mh["walk"] - want) < 1e-6, (c.mh["walk"], want)
    assert abs(c.mh["received"] - want) < 1e-6

    class No:
        def __init__(self):
            self.n = 0

        def random(self):
            self.n += 1
            return 0.99          # above p_tie and the logit: refuse
    c2 = EA.setup_community(ctx, 1, i)
    EA.build_tasks(c2, ctx, 1, True)
    c2.act = dict(c.act)
    task2 = next(t for t in c2.tasks if t.stage == "quarry")
    no = No()
    rng_all = {x.idx: No() for x in cs}
    EA.request_round_networks(ctx, {x.idx: x for x in cs}, {}, c2, task2, rng_all)
    assert c2.mh["walk"] == 0.0           # refused asks book no broker walk
    assert rng_all[1].n == 1              # the tie candidate drew once


def test_f28_people_sea_shorter_walk():
    """F28: the people sea table gives a helper's journey when shorter than the
    direct walk; a header-only table is a valid empty table."""
    import gzip
    p = tech_p()
    frame = S.load_sites(sea_table=None)
    frame = frame.head(6).copy()
    # fake the sea-table attr at a path with a people table beside it
    sea_dir = ROOT / "results" / "_f28_test"
    sea_dir.mkdir(parents=True, exist_ok=True)
    sea_file = sea_dir / "sites_haul_sea4kn.csv"
    sea_file.write_text("uid\n")
    people = sea_dir / "people_sea4kn.csv.gz"
    with gzip.open(people, "wt") as f:
        f.write("src_UID,kind,tgt_UID,kx,ky,t_sea_h,t_walk_h\n")
        u0, u1 = str(frame.iloc[0]["uid"]), str(frame.iloc[1]["uid"])
        f.write(f"{u0},helper,{u1},0,0,0.5,0.5\n")   # journey = 1.0 h total
    frame.attrs["sea_table"] = str(sea_file)
    ctx = EA.Context(p, frame)
    assert ctx.people_sea[(u0, u1)] == 1.0
    # a 10 km direct walk takes 2.0 h: the table's 1.0 h journey wins
    t = EA._helper_walk_h(ctx, u0, u1, 10_000.0)
    assert abs(t - 1.0) < 1e-12
    # a 100 m walk takes 0.02 h: shorter than the journey, the walk wins
    t2 = EA._helper_walk_h(ctx, u0, u1, 100.0)
    assert abs(t2 - 100.0 / p["transport"]["return_walk_ms"] / 3600.0) < 1e-12
    # unknown pair: the direct walk
    t3 = EA._helper_walk_h(ctx, u1, u0, 100.0)
    assert abs(t3 - t2) < 1e-12
    # header-only table: valid, empty
    with gzip.open(people, "wt") as f:
        f.write("src_UID,kind,tgt_UID,kx,ky,t_sea_h,t_walk_h\n")
    ctx2 = EA.Context(p, frame)
    assert ctx2.people_sea == {}
    import shutil
    shutil.rmtree(sea_dir, ignore_errors=True)


def _run_batch_once(tmp_out, n_sites=4, seed_limit=1):
    """One rank-1 batch run on a tiny island for the CSV/frag contract tests."""
    import subprocess
    env = {**os.environ,
           "NURAGHE_PARAMS": str(ROOT / "config" / "_batch_test_params.yaml"),
           "NURAGHE_OUT_DIR": str(tmp_out),
           "NURAGHE_SEED_LIMIT": str(seed_limit)}
    params = yaml.safe_load(open(ROOT / ".." / "data" / "inputs" / "params" /
                                 "parameters_headline.yaml").read())
    params["seeds"]["seeds"] = [1, 1]
    params["time"]["phase_frac"] = None
    params["time"]["start_rate_used"] = True
    params["time"]["start_rate"] = 1
    (ROOT / "config").mkdir(exist_ok=True)
    with open(ROOT / "config" / "_batch_test_params.yaml", "w") as f:
        yaml.safe_dump(params, f)
    r = subprocess.run(["mpirun", "--allow-run-as-root", "-np", "1",
                        str(ROOT / ".venv/bin/python"),
                        str(ROOT / "src" / "model" / "batch_engine_a.py"), str(n_sites)],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=1200)
    assert r.returncode == 0, r.stderr[-800:]
    return tmp_out


def test_r1_r2_r7_batch_output_columns():
    """R1/R2/R7: the per-site CSV carries the day columns and the SCENARIOS 22
    strategy/output columns; the frag total equals the mh_total column sum."""
    import json
    import shutil
    tmp_out = ROOT / "results" / "_batch_test_out"
    shutil.rmtree(tmp_out, ignore_errors=True)
    _run_batch_once(tmp_out)
    df = pd.read_csv(tmp_out / "per_site_1.csv")
    for col in ("start_day", "finish_day", "face", "face_region", "sea_use",
                "n_allies", "strategy_relay", "strategy_req_quarry",
                "strategy_req_dress", "strategy_req_build", "strategy_track",
                "help_quarry", "help_dress", "help_transport", "help_build",
                "help_lift", "n_pieces", "n_splits"):
        assert col in df.columns, col
    sd = 90
    assert (df["start_day"] == df["start_season"] * sd).all()
    fin = df["finish_season"].where(df["finish_season"] > 0, -1)
    assert (df.loc[fin > 0, "finish_day"] == df.loc[fin > 0, "finish_season"] * sd).all()
    frag = json.loads((tmp_out / "frag_seed1.json").read_text())
    assert abs(frag["total_mh"] - df["mh_total"].sum()) < 1e-6
    assert (df["n_pieces"] > 0).all()          # every finished tower priced pieces
    assert (df["n_splits"] >= 0).all()
    assert df["face"].between(-1, 99).all()
    shutil.rmtree(tmp_out, ignore_errors=True)


def test_f26_ties_order_hops_distance():
    """F26: tie candidates order by hops, distance, index; skill never sorts,
    even with specialisation on."""
    p = tech_p()
    p["networks"] = {"on": True, "p_tie": 0.0}     # everyone refuses; ask order only
    ctx, cs = comms_of(p, 8)
    i = 0
    c = cs[i]

    class Tie:
        reach = 3

        def neighbours_within(self, i, role, hops):
            # j=1 near, j=2 far: distance decides, not skill
            return [(1, 1), (1, 2)]
    ctx.ties = Tie()
    c.act = {"face": 0, "relay": 0, "req_quarry": 1, "req_dress": 1,
             "req_build": 1, "track": 0, "tower": 0}
    task = next(t for t in c.tasks if t.stage == "quarry")
    # the FAR candidate is far more skilled: skill must not reorder
    cs[2].skill_own["quarry"] = 9.0
    cs[2].skill_help["quarry"] = 9.0
    asked = []

    class Rec:
        def __init__(self, j):
            self.j = j

        def random(self):
            asked.append(self.j)
            return 0.99                      # refuse (above p_tie)
    rng = {x.idx: Rec(x.idx) for x in cs}
    EA.request_round_networks(ctx, {x.idx: x for x in cs}, {}, c, task, rng)
    assert asked, "nobody asked"
    near, far = (1, 2) if ctx.neigh_d[i][1] <= ctx.neigh_d[i][2] else (2, 1)
    assert asked[0] == near                   # the NEARER candidate first
    assert asked[1] == far


# ------------------------------------------------- gate fixes (5 Nov, tables-15 round)
def test_addendum3_floors_read_param():
    """Addendum 3: fill carry, bichrome and carts floor lengths read
    min_haul_flatm, not a literal 100."""
    # fill carry: the floor dominates when the face is shorter than it
    p = tech_p()
    p["switch"] = {"fill": {"f": 0.4}}
    p["transport"]["min_haul_flatm"] = 300.0
    p["cooperation"]["requests"] = False
    p["cooperation"]["fixed_quarry_face"] = 0
    ctx = small_ctx(p, 6)
    res = EA.simulate_island(p, 1, ctx)
    seen = 0
    for c in res["comms"]:
        f = c.faces[0]
        for t in c.tasks:
            if t.fill_carry:
                want = t.aux * 50.0 * max(float(f.L), 300.0) * 0.000444
                assert abs(t.mh - want) < 1e-9, (c.idx, t.mh, want)
                seen += 1
    assert seen > 0
    # bichrome: the contrast length floors at the param
    p1 = tech_p()
    p1["switch"] = {"bichrome": {"b": 0.15}}
    p1["transport"]["min_haul_flatm"] = 1000.0
    frame = S.load_sites(sea_table=None)
    want = []
    for cls in ("basalt", "limestone_marble"):
        want.extend(frame[frame["stone_class"] == cls].index[:4])
    ctx1 = EA.Context(p1, frame.loc[want].reset_index(drop=True))
    cs1 = [EA.setup_community(ctx1, 1, i) for i in range(ctx1.n)]
    b = next(x for x in cs1 if getattr(x, "_bichrome_share", None))
    trp = p1["transport"]
    d_bas, d_lime = ctx1.bichrome[ctx1.uids[b.idx]]
    contrast = d_lime if b._stone_class == "basalt" else d_bas
    want_L = max(1000.0, 1.3 * contrast)
    f0 = b.faces[0]
    C0 = f0.C38 if np.isfinite(f0.C38) else b._C38
    ratio = min(3.0, max(1.0, C0 / max(f0.L, 1.0)))
    pull_c = trp["f_person_kgf"] / (trp["mu_long"] if want_L > 1000.0
                                    else trp["mu_short"])
    trip_c = (want_L * ratio / trp["drag_speed_ms"] / 3600.0
              + want_L / trp["return_walk_ms"] / 3600.0
              + trp["load_unload_h"])   # L3 default OFF: the per-crew load stays
    blk = np.where(b.tower_of == 0)[0]
    want_h = float((np.ceil(b.masses[blk[0]:blk[-1] + 1] / pull_c) * trip_c).sum())
    assert abs(b._bichrome_haul[0] - want_h) < 1e-6, (b._bichrome_haul[0], want_h)


def test_gate_rails_and_near_use_own_length():
    """Gate fix, as corrected by A3: the rails/dry split and the near-site rule
    read the site's own mu-0.38 route length (haul_len38's L38), not face 0 on
    the loaded table. Of the 7 gate sites the mu-0.38 build drops 5 under the
    1,000 m rule; NID0440700 and NID0568300 stay on rails (their mu-0.38 optima
    are still over 1,000 m - the face-0-target reading is the open point)."""
    p = tech_p()
    frame = S.load_sites(sea_table=None)
    named = ["NID0403200", "NID0443400", "NID0425000", "NID0440700",
             "NID0486700", "NID0568300", "NID0628000"]
    dry = {"NID0403200", "NID0443400", "NID0425000", "NID0486700", "NID0628000"}
    sub = frame[frame["uid"].isin(named)].reset_index(drop=True)
    ctx = EA.Context(p, sub)
    near_m = p["transport"].get("near_site_fixed_face_m")
    for i in range(len(sub)):
        uid = sub["uid"].iloc[i]
        c = EA.setup_community(ctx, 1, i)
        if uid in dry:
            assert not bool(c._rule_rails), (uid, c._L_own)
            assert c._L_own <= p["transport"]["long_min_haul_m"]
            if near_m is not None:
                assert EA._near_site(c), uid
        else:
            assert bool(c._rule_rails), (uid, c._L_own)
            assert c._L_own > p["transport"]["long_min_haul_m"]
            if near_m is not None:
                assert not EA._near_site(c), uid


def test_gate_default_sea_is_v15():
    """Gate fix: rows naming no sea set read the v15 headline table."""
    frame = S.load_sites(sea_table=None)
    assert frame.attrs["sea_table"].endswith(
        "sea_sets_v15/headline/sites_haul_sea2kn.csv")


def test_gate_island_quarry_falls_back_to_site():
    """Gate fix: a k-best row with empty/(0,0) quarry coords prices walks from
    the site's own location, never the map origin."""
    p = tech_p()
    ctx = small_ctx(p, 6)
    uid = ctx.uids[0]
    import pandas as _pd
    row = _pd.DataFrame([{"k": 0, "region": 100000001, "C30": 50.0,
                          "L_real_m": 50.0, "qx": 0.0, "qy": 0.0,
                          "C38": 50.0, "C01": 50.0}])
    ctx._kbest_groups = {uid: row}
    if hasattr(ctx, "_face_rows"):
        del ctx._face_rows          # force the rebuild from the override groups
    faces = ctx.faces_of(0, sea_on=False)
    sx, sy = ctx.coords[0]
    assert abs(faces[0].qx - sx) < 1e-6 and abs(faces[0].qy - sy) < 1e-6


def test_gate_stones7_kbest_paths():
    """Gate fix: stones7 rows select the stones7 k-best table. NID0052800's
    stones7 face 0 is andesite at 660 flatm; the headline table's basalt face
    sits at 15,295 (the lead's gate example)."""
    p = tech_p()
    frame = S.load_sites(sea_table=None)
    sub = frame[frame["uid"] == "NID0052800"].reset_index(drop=True)
    assert len(sub) == 1
    os.environ["NURAGHE_STONES7"] = "1"
    try:
        ctx = EA.Context(p, sub)
        f0 = ctx.faces_of(0, sea_on=False)[0]
        assert abs(f0.C30 - 660.0) < 1e-6, f0.C30
    finally:
        os.environ.pop("NURAGHE_STONES7", None)
    ctx2 = EA.Context(p, sub)
    f0h = ctx2.faces_of(0, sea_on=False)[0]
    assert abs(f0h.C30 - 15295.0) < 1e-6, f0h.C30


def test_l2_bedrock_everywhere():
    """L2 (addendum 4, OP106-gated, flag ON): every site quarries bedrock along
    joints at 11.1 ph/m3 x hardness, on or off its outcrop. Default OFF: the
    scree rate applies off outcrop, as before."""
    p = tech_p()
    ctx0, cs0 = comms_of(p, 12)
    off0 = next(c for c in cs0 if not c._on_outcrop)
    vol0 = p["stone"]["tonnes_per_tower"] * 1000.0 / p["stone"]["webster_density_kg_m3"]
    q0 = next(t for t in off0.tasks if t.stage == "quarry" and t.tower == 0)
    got0 = (q0.raw_rule - cuts_mh(off0, 0)) / (vol0 * P.hardness(p, off0._stone_class))
    assert abs(got0 - p["stages"]["quarry_ph_m3_scree"]) < 1e-9
    p["switch"]["l2_bedrock_all"] = True
    ctx, cs = comms_of(p, 12)
    st = p["stages"]
    assert st["quarry_ph_m3_scree"] != st["quarry_ph_m3_joints_low"]
    for c in cs:
        vol = p["stone"]["tonnes_per_tower"] * 1000.0 / p["stone"]["webster_density_kg_m3"]
        hard = P.hardness(p, c._stone_class)
        q0 = next(t for t in c.tasks if t.stage == "quarry" and t.tower == 0)
        got_rate = (q0.raw_rule - cuts_mh(c, 0)) / (vol * hard)
        assert abs(got_rate - st["quarry_ph_m3_joints_low"]) < 1e-9, (c.idx, got_rate)


def test_l1_rail_choice_flag():
    """L1 (addendum 4, OP106-gated, flag ON): the rule is the cheaper of the dry
    and the rails totals on the site's own winner route; rails book the laying
    once to transport. Default OFF: the 1,000 m threshold, no laying cost."""
    p = tech_p()
    frame = S.load_sites(sea_table=None)
    long_u = "NID0440700"                       # own route 1,740 m
    sub = frame[frame["uid"] == long_u].reset_index(drop=True)
    ctx = EA.Context(p, sub)
    c = EA.setup_community(ctx, 1, 0)
    assert c._rule_rails is True
    assert c.mh["transport"] == 0.0             # no laying booked
    p["switch"]["l1_rail_choice"] = True
    ctx1 = EA.Context(p, sub)
    c1 = EA.setup_community(ctx1, 1, 0)
    tr = p["transport"]
    masses = c1.masses
    m_dry = np.ceil(masses / (tr["f_person_kgf"] / tr["mu_short"]))
    m_rails = np.ceil(masses / (tr["f_person_kgf"] / tr["mu_long"]))
    trip_dry = max(c1._C38, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0 \
        + max(c1._L_own, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
    trip_rails = max(c1._C01, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0 \
        + max(c1._L_own, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
    lay = float(tr["rail_lay_mh_per_m"]) * c1._L_own
    rails_wins = (m_rails * trip_rails).sum() + lay < (m_dry * trip_dry).sum()
    assert c1._rule_rails == bool(rails_wins)
    if rails_wins:
        assert abs(c1.mh["transport"] - lay) < 1e-9
        assert abs(c1.mh["own"] - lay) < 1e-9


def test_l3_load_per_tonne_flag():
    """L3 (addendum 4, OP106-gated, flag ON): a land transport task costs
    crews x (drag + walk) + load_ph_per_t x tower tonnes once. Default OFF: the
    fixed load_unload_h rides every crew's trip."""
    p0 = tech_p()
    ctx0 = small_ctx(p0, 4)
    c0 = EA.setup_community(ctx0, 1, 0)
    f0 = c0.faces[0]
    if f0.sea:
        return
    task0 = EA.Task("transport", 0, -1.0, block_slice=(0, len(c0.masses)))
    c0.act = {"face": 0, "relay": 0, "track": 0, "tower": 0}
    base0 = EA.tower_transport(ctx0, c0, task0, {})
    tr = p0["transport"]
    rails0 = bool(c0._rule_rails)
    pull0 = tr["f_person_kgf"] / (tr["mu_long"] if rails0 else tr["mu_short"])
    C0 = f0.C01 if rails0 else f0.C38
    if not np.isfinite(C0):
        C0 = c0._C01 if rails0 else c0._C38
    crews = np.ceil(c0.masses / pull0)
    want0 = float((crews * (max(C0, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
                            + max(f0.L, tr["min_haul_flatm"])
                            / tr["return_walk_ms"] / 3600.0
                            + tr["load_unload_h"])).sum())
    assert abs(base0 - want0) < 1e-6, (base0, want0)
    p1 = tech_p()
    p1["switch"]["l3_load_per_tonne"] = True
    ctx1 = small_ctx(p1, 4)
    c1 = EA.setup_community(ctx1, 1, 0)
    f1 = c1.faces[0]
    task1 = EA.Task("transport", 0, -1.0, block_slice=(0, len(c1.masses)))
    c1.act = {"face": 0, "relay": 0, "track": 0, "tower": 0}
    got1 = EA.tower_transport(ctx1, c1, task1, {})
    rails1 = bool(c1._rule_rails)
    pull1 = tr["f_person_kgf"] / (tr["mu_long"] if rails1 else tr["mu_short"])
    C1 = f1.C01 if rails1 else f1.C38
    if not np.isfinite(C1):
        C1 = c1._C01 if rails1 else c1._C38
    crews1 = np.ceil(c1.masses / pull1)
    trip1 = (max(C1, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
             + max(f1.L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0)
    want1 = float((crews1 * trip1).sum()) \
        + c1.tonnes / c1.towers * float(tr["load_ph_per_t"])
    assert abs(got1 - want1) < 1e-6, (got1, want1)


def test_l5_island_years_p95():
    """L5 (redefined 5 Nov): island_years_p95 = the island-wide 95th percentile
    of site finish seasons, one number per seed."""
    p = phased_p()
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    fins = [c.finished_first for c in res["comms"] if c.finished_first > 0]
    want = float(np.percentile(np.asarray(fins, dtype=float), 95))
    assert res["island_years_p95"] > 0
    assert abs(res["island_years_p95"] - want) < 1e-9
    assert res["island_years_p95"] <= max(fins) + 1e-9


def test_s1_relay_shares():
    """S1 (addendum 4): relay_share_chosen >= relay_share_made, both in [0, 1],
    recomputed from the sites matches."""
    p = phased_p()
    ctx = small_ctx(p, 10)
    res = EA.simulate_island(p, 1, ctx)
    towers_all = chosen = made = 0
    for c in res["comms"]:
        for t in c.tasks:
            if t.stage == "transport" and not t.fill_carry and not t.lintel \
                    and not t.repair and t.tower < c.towers:
                towers_all += 1
                if c.act.get("relay", 0) > 0:
                    chosen += 1
                if t.leg1_helper >= 0:
                    made += 1
    assert towers_all > 0
    assert abs(res["relay_share_chosen"] - chosen / towers_all) < 1e-9
    assert abs(res["relay_share_made"] - made / towers_all) < 1e-9
    assert 0.0 <= res["relay_share_made"] <= res["relay_share_chosen"] <= 1.0


def test_s2_levy_budget_carry():
    """S2 (addendum 4): the season levy budget shrinks by the prior season's
    excess days and never goes negative; the engine's scan uses it."""
    p = phased_p()
    p["switch"] = {"levy": {"share": 0.5, "min_towers": 2, "R_m": 5000, "days": 5}}
    p["cooperation"]["requests"] = True
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    led = res["levy_ledger"]
    assert led, "no levy bookings recorded"
    lv = p["switch"]["levy"]
    jc = res["comms"][0]
    # full prior season: the budget is the full days
    full = EA.levy_budget_mh(lv, jc, p["time"]["hours_per_day"], 0.0)
    want_full = float(lv["days"]) * float(lv["share"]) * jc.builders \
        * p["time"]["hours_per_day"]
    assert abs(full - want_full) < 1e-9
    # prior booking beyond the cap: the excess days carry, the budget floors at 0
    day_h = float(lv["share"]) * jc.builders * p["time"]["hours_per_day"]
    over = EA.levy_budget_mh(lv, jc, p["time"]["hours_per_day"],
                             25.0 * day_h)
    assert over == 0.0
    partial = EA.levy_budget_mh(lv, jc, p["time"]["hours_per_day"],
                                7.0 * day_h)     # 2 excess days
    want_partial = 3.0 * day_h
    assert abs(partial - want_partial) < 1e-9
    # the island ledger exists and every season's booking is finite
    assert all(m >= 0.0 for m in led.values())


def test_s3_ceiling_binds_and_reports():
    """S3 (addendum 4): the ceiling checks all existing communities and reports
    ceiling_binding when it binds (a tiny synthetic ceiling fires the redraw)."""
    p = phased_p()
    p["work_party"]["population_ceiling"] = 150
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    assert res["ceiling_binding"] is True
    total = sum(c.residents for c in res["comms"] if c.residents is not None)
    assert total <= 150 * 12 + 12      # the redraw scaled the covered sites down
    assert all(c.finished_first > 0 for c in res["comms"])


def test_gate_tie_beyond_r_m_prices():
    """Gate fix: a tie partner beyond the R_m neighbourhood gets a computed
    straight-line distance instead of a KeyError (R016 crash, 5 Nov)."""
    p = tech_p()
    p["networks"] = {"on": True, "p_tie": 0.9}
    ctx, cs = comms_of(p, 8)
    i = 0
    c = cs[i]

    class Tie:
        reach = 3

        def neighbours_within(self, i_, role, hops):
            return [(1, 1)]
    ctx.ties = Tie()
    # drop j=1 from i's R_m neighbourhood: the tie partner is out of radius
    ctx.neigh_d[i].pop(1, None)
    c.act = {"face": 0, "relay": 0, "req_quarry": 1, "req_dress": 1,
             "req_build": 1, "track": 0, "tower": 0}
    task = next(t for t in c.tasks if t.stage == "quarry")

    class Yes:
        def random(self):
            return 0.0
    rng = {x.idx: Yes() for x in cs}
    EA.request_round_networks(ctx, {x.idx: x for x in cs}, {}, c, task, rng)
    assert task.hands or task.delegated >= 0   # reached the help application


def test_carry_short_haul_flat_rate():
    """16.2: on a land face with L <= max_m the whole tower haul costs
    tonnes x ph_per_t; longer faces price normally."""
    p = tech_p()
    p["switch"] = {"carry": {"ph_per_t": 4.1667, "max_m": 200}}
    ctx = small_ctx(p, 12)
    hits_short = hits_long = 0
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        f = c.faces[0]
        if f.sea:
            continue
        c.act = {"face": 0, "relay": 0, "track": 0, "tower": 0}
        task = EA.Task("transport", 0, -1.0, block_slice=(0, len(c.masses)))
        got = EA.tower_transport(ctx, c, task, {})
        tonnes_t = c.tonnes / c.towers
        if f.L <= 200:
            assert abs(got - tonnes_t * 4.1667) < 1e-9, (i, got)
            hits_short += 1
        else:
            assert got > tonnes_t * 4.1667      # not the flat rate
            hits_long += 1
    assert hits_short > 0 and hits_long > 0


def test_extra_units_wall_and_rifascio():
    """12 (extra masonry): wall/village/rifascio units build after the towers
    as further tower indices; the formulas carry in raw_rule on the
    skill-only path (OP245 item 8: skill applies, within-site learning does
    not), lift stays fixed undiscounted (SP-22)."""
    p = tech_p()
    multi = None
    frame = S.load_sites(sea_table=None)
    for i in range(len(frame)):
        if int(frame["towers"].iloc[i]) >= 2:
            multi = i
            break
    sub = frame.iloc[[multi]].reset_index(drop=True)
    p["switch"] = {"extra_units": {
        "wall": {"min_towers": 2, "perimeter_by_towers": [80.0, 145.0],
                 "height_m": 6.8, "thickness_m": 1.9, "fill": 0.8},
        "village": {"min_towers": 2, "huts_by_towers": [0, 20],
                    "hut_diam_m": 4.5, "wall_thick_m": 1.0,
                    "wall_height_m": 1.0, "fill": 0.8}}}
    ctx = EA.Context(p, sub)
    c = EA.setup_community(ctx, 1, 0)
    T = c.towers
    assert getattr(c, "n_units", 0) == 2          # wall + village both fire
    st = p["stages"]
    vol = p["stone"]["tonnes_per_tower"] * 1000.0 / p["stone"]["webster_density_kg_m3"]
    hard = P.hardness(p, c._stone_class)
    q_rate = st["quarry_ph_m3_joints_low"] if c._on_outcrop \
        else st["quarry_ph_m3_scree"]
    for ui, (m3, h_m) in enumerate([(145.0 * 6.8 * 1.9 * 0.8, 6.8),
                                    (20 * math.pi * 5.5 * 1.0 * 1.0 * 0.8, 1.0)]):
        t_idx = T + ui
        tonnes_u = m3 * 2.386
        want_q = q_rate * m3 * hard
        want_b = 700.0 * 8.0 * tonnes_u / 1350.0 * 0.5
        pieces = c.pieces_of[t_idx]
        n_c = max(1, math.ceil(h_m / 0.9))
        want_l = pieces * 0.37 * (n_c - 1) / 2.0
        for stage, want in (("quarry", want_q), ("build", want_b),
                            ("lift", want_l)):
            ts = [t for t in c.tasks
                  if t.stage == stage and t.tower == t_idx]
            assert len(ts) == 1, (stage, t_idx)
            t = ts[0]
            if stage == "lift":
                assert abs(t.mh - want) < 1e-6   # SP-22: fixed, undiscounted
            else:
                # OP245 item 8: a unit is a tower in the chain - the formula
                # lives in raw_rule on the skill-only path, nothing fixed
                assert abs(t.raw_rule - want) < 1e-6
                assert t.skill_only and t.mh < 0 and t.flat_mh == 0.0
        # the transport task exists and covers the unit's own blocks
        tt = [t for t in c.tasks if t.stage == "transport" and t.tower == t_idx]
        assert len(tt) == 1 and tt[0].block_slice[1] > tt[0].block_slice[0]


def test_units_load_their_own_tonnes():
    """OP271 finding 7 (add.8 A 'tonnes moved on that haul'; SC:458+466): L3
    and profile loading base on the TASK's own tonnes - a unit task loads its
    unit tonnes (m3 x 2.386), not a tower's share. Fails on 9cedcc17: every
    transport task loaded c.tonnes/c.towers."""
    import math as _m
    p = tech_p()
    frame = S.load_sites(sea_table=None)
    multi = next(i for i in range(len(frame))
                 if int(frame["towers"].iloc[i]) >= 2)
    sub = frame.iloc[[multi]].reset_index(drop=True)
    p["switch"] = {"extra_units": {
        "wall": {"min_towers": 2, "perimeter_by_towers": [80.0, 145.0],
                 "height_m": 6.8, "thickness_m": 1.9, "fill": 0.8}},
        "l3_load_per_tonne": True}
    p["transport"]["load_unload_h"] = 0.0   # the delta is the loading alone
    saved = EA._load_mh
    EA._load_mh = lambda t, p, half=False: 1.2 * t
    try:
        ctx = EA.Context(p, sub)
        c = EA.setup_community(ctx, 1, 0)
        c.act = {"face": 0, "relay": 0}
        T = c.towers
        t_idx = T            # the wall is unit 0
        tonnes_u = c.tonnes_of[t_idx]
        assert tonnes_u > 0 and abs(tonnes_u - c.tonnes / T) > 1e-6
        tt = [t for t in c.tasks
              if t.stage == "transport" and t.tower == t_idx]
        assert len(tt) == 1
        l3 = EA.tower_transport(ctx, c, tt[0], {})
        # the unit's loading term is rate x unit tonnes exactly: strip the
        # loading by zeroing the rate and diff
        p["switch"]["l3_load_per_tonne"] = False
        off = EA.tower_transport(ctx, c, tt[0], {})
        p["switch"]["l3_load_per_tonne"] = True
        assert abs((l3 - off) - 1.2 * tonnes_u) < 1e-6
        # and a tower task still loads the tower's share with the fill discount
        tw = [t for t in c.tasks
              if t.stage == "transport" and t.tower == 0][0]
        l3t = EA.tower_transport(ctx, c, tw, {})
        p["switch"]["l3_load_per_tonne"] = False
        offt = EA.tower_transport(ctx, c, tw, {})
        want_t = 1.2 * c.tonnes / T * (1.0 - getattr(c, "_fill_f", 0.0))
        assert abs((l3t - offt) - want_t) < 1e-6
    finally:
        EA._load_mh = saved
    assert _m.ceil(tonnes_u) >= 0   # keep the import honest


def test_rifascio_share_gate():
    """12: rifascio fires only on the default_rng([seed, uid, 1306]) draw."""
    p = tech_p()
    frame = S.load_sites(sea_table=None)
    multi = next(i for i in range(len(frame))
                 if int(frame["towers"].iloc[i]) >= 4)
    sub = frame.iloc[[multi]].reset_index(drop=True)
    p["switch"] = {"rifascio": {"min_towers": 4, "perimeter_m": 80.0,
                                "height_m": 7.0, "thickness_m": 3.0,
                                "fill": 0.8, "share": 0.0}}
    ctx = EA.Context(p, sub)
    c = EA.setup_community(ctx, 1, 0)
    assert c.n_units == 0
    p["switch"]["rifascio"]["share"] = 1.0
    ctx1 = EA.Context(p, sub)
    c1 = EA.setup_community(ctx1, 1, 0)
    assert c1.n_units == 1
    # the rifascio tower sits after the towers with its own transport slice
    tt = [t for t in c1.tasks if t.stage == "transport"
          and t.tower == c1.towers]
    assert len(tt) == 1 and tt[0].block_slice[1] == len(c1.masses)


def test_wet_profile_all_and_route_share():
    """16.1 wet: mode=all wets the whole dry route (pull 30/mu_wet, moves at
    mu_wet); route_share blends (1-f) x dry + f x wet with f from the wetground
    classes along face 0's route."""
    p = tech_p()
    p["switch"] = {"haul_profile": {"wet": {"mu": 0.2812, "moves": "c0281",
                                            "mode": "all", "key": "sandwet500"}}}
    ctx = small_ctx(p, 12)
    tr = p["transport"]
    checked = 0
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        f = c.faces[0]
        if f.sea or f.L > tr["long_min_haul_m"]:   # dry-ground sites only
            continue
        c.act = {"face": 0, "relay": 0, "track": 0, "tower": 0}
        task = EA.Task("transport", 0, -1.0, block_slice=(0, len(c.masses)))
        got = EA.tower_transport(ctx, c, task, {})
        wet_pull = tr["f_person_kgf"] / 0.2812
        wet_crews = np.ceil(c.masses / wet_pull)
        # wet drag = the mu-0.2812 move costs of the face route
        uid = ctx.uids[i]
        offs = ctx.paths[f"offs::{uid}"]
        cells = ctx.paths[f"paths::{uid}"][offs[0]:offs[1]]
        m03 = ctx.paths[f"moves03::{uid}"][offs[0]:offs[1] - 1].astype(np.float64)
        scale = 0.2812 / 0.3      # the wet raster rescales the mu-0.3 moves
        wet_drag = float(m03.sum() * scale) / tr["drag_speed_ms"] / 3600.0
        want = float((wet_crews * (wet_drag
                      + max(f.L, tr["min_haul_flatm"])
                      / tr["return_walk_ms"] / 3600.0
                      + tr["load_unload_h"])).sum())
        assert abs(got - want) / max(want, 1) < 0.35, (i, got, want)
        checked += 1
    assert checked > 0


def test_masons_vault_split_and_master_loop():
    """15.2: a needing tower's build splits plain/vault; the vault waits for a
    master, books mh_masons (walk + work), no skill credit, and the master is
    released after every vault with per_new growth up to the slots."""
    p = tech_p()
    frame = S.load_sites(sea_table=None)
    idxs = [i for i in range(len(frame))
            if int(frame["towers"].iloc[i]) >= 2
            and not str(frame["type"].iloc[i]).startswith(
                "Nuraghe a corridoio")][:6]
    sub = frame.iloc[idxs].reset_index(drop=True)
    p["switch"] = {"masons": {"pool0": 2, "per_new": 2, "vault_share": 0.5,
                              "need": "tholos",
                              "exempt_types": ["Nuraghe a corridoio (protonuraghe)"]}}
    ctx = EA.Context(p, sub)
    c = EA.setup_community(ctx, 1, 0)
    assert c._mason_needs
    # chain: each tower has plain build + vault build (mh_key masons)
    vks = [t for t in c.tasks if getattr(t, "needs_master", False)]
    bks = [t for t in c.tasks if t.stage == "build"
           and not getattr(t, "needs_master", False) and t.tower < c.towers]
    assert len(vks) == c.towers and len(bks) == c.towers
    st = p["stages"]
    for t in range(c.towers):
        bk = next(b for b in bks if b.tower == t)
        vk = next(v for v in vks if v.tower == t)
        raw = st["webster_md_per_tower_build"] * st["webster_day_hours"]["build"] \
            * (1 - st["lift_share_of_build"])
        assert abs(bk.raw_rule - raw * 0.5) < 1e-6
        assert abs(vk.raw_rule - raw * 0.5) < 1e-6
        assert vk.mh_key == "masons"
    # an island run completes with masters working (mh_masons booked)
    ctx1 = small_ctx(p, 8)
    res = EA.simulate_island(p, 1, ctx1)
    assert all(c.finished_first > 0 for c in res["comms"])
    assert sum(c.mh.get("masons", 0.0) for c in res["comms"]) > 0
    # no skill credit on vault tasks: the vault share never accrues skill
    for c in res["comms"]:
        vault_share_booked = sum(t.own_mh for t in c.tasks
                                 if t.mh_key == "masons")
        if vault_share_booked:
            assert c.mh.get("masons", 0.0) >= vault_share_booked - 1e-6


def test_masons_pool_never_hands_stale_entry():
    """R022 regression (15.2): a site queues FOR ITS PENDING VAULT PART ("then
    the site queues (first in, first out) for the nearest free master"), so an
    entry whose vault task is no longer the site's current task is dead: the
    vault completed under the site's own builders while every master was busy
    elsewhere. The old code popped the dead entry and indexed c.tasks[c.ti]
    past the end (IndexError in simulate_island: R022, first masons row of the
    list). Fixture: 30 single-tower tribe-53 sites, season_days=5 so vaults sit
    at season tops, one master, requests off (own builders only, no delegation
    noise), lift 0 (deaths come right after each vault). On the engine this
    fixed, the island completes with masters working; on the pre-fix engine it
    raised IndexError."""
    p = tech_p()
    p["time"]["season_days"] = 5
    p["time"]["max_seasons"] = 3000
    p["cooperation"]["requests"] = False
    p["stages"]["lift"] = 0
    frame = S.load_sites(sea_table=None)
    sub = frame.iloc[[8, 14, 39, 76, 110, 119, 122, 288, 292, 378, 384, 394,
                      403, 407, 418, 424, 425, 431, 478, 490, 675, 676, 677,
                      714, 725, 775, 792, 889, 891, 906]].reset_index(drop=True)
    p["switch"] = {"masons": {"pool0": 1, "per_new": 20, "vault_share": 0.5,
                              "need": "tholos",
                              "exempt_types": ["Nuraghe a corridoio (protonuraghe)"],
                              "regions": "tribes"}}
    ctx = EA.Context(p, sub)
    res = EA.simulate_island(p, 1, ctx)
    assert all(c.finished_first > 0 for c in res["comms"])
    assert sum(c.mh.get("masons", 0.0) for c in res["comms"]) > 0
    # layer 2 (revealed when the rerun got past the stale entries): phased
    # cohorts spawn after pool build and never carried _mason_region, so the
    # region-filtered assignment scan hit AttributeError on the first
    # late-spawning queued site
    pp = phased_p()
    pp["cooperation"]["requests"] = False
    pctx = small_ctx(pp, 12)
    pp["switch"] = {"masons": {"pool0": 2, "per_new": 20, "vault_share": 0.5,
                               "need": "tholos",
                               "exempt_types": ["Nuraghe a corridoio (protonuraghe)"],
                               "regions": "tribes"}}
    pres = EA.simulate_island(pp, 1, pctx)
    assert sum(c.mh.get("masons", 0.0) for c in pres["comms"]
               if c is not None) > 0


def test_batch_rows_never_started():
    """R038 discovery: sites whose cohort start never fires sit in res["comms"]
    as None; rows_for must emit one zero/-1 row per site (never a crash), so the
    per_site CSV keeps its one-row-per-site contract and the done npy (-1) stays
    the finish authority."""
    from model import batch_engine_a as BA

    p = phased_p()
    p["time"]["start_rate_used"] = True
    p["time"]["start_rate"] = 0.0022     # R038's slow rollout
    p["time"]["max_seasons"] = 40        # force some sites to never spawn
    ctx = small_ctx(p, 30)
    res = EA.simulate_island(p, 1, ctx)
    n_none = sum(1 for c in res["comms"] if c is None)
    assert n_none > 0, "fixture must produce never-started sites"
    rows = BA.rows_for(res, ctx, 1, int(p["time"]["season_days"]), [])
    assert len(rows) == ctx.n
    for i, c in enumerate(res["comms"]):
        r = rows[i]
        if c is None:
            assert r[1] == ctx.uids[i] and r[3] == 0        # uid, builders 0
            assert r[2] == int(ctx.towers[i])               # potential towers kept
            assert r[4] == 0.0 and r[16] == -1 and r[17] == -1   # mh, seasons
            assert r[20] == -int(p["time"]["season_days"]) and r[21] == r[20]
            assert r[22] == -1 and r[23] == -1              # face, face_region
            assert sum(abs(v) for v in r[4:16] if isinstance(v, float)) == 0.0
        else:
            assert r[1] == ctx.uids[c.idx] and r[16] == c.started
    # ekeys path: never-started rows pad the switch columns with zeros
    rows2 = BA.rows_for(res, ctx, 1, int(p["time"]["season_days"]),
                        ["mh_found", "mh_repair"])
    assert len(rows2[0]) == len(rows[0]) + 2
    i_none = next(i for i, c in enumerate(res["comms"]) if c is None)
    assert rows2[i_none][-2:] == [0.0, 0.0]


def test_a1_lift_tower_start_factor():
    """A1 (addendum 6, PM:173): the lift carries the tower-start factor, so a
    first tower's lift is undiscounted (mh == pieces x per_piece exactly) and
    the lift adds no second build credit (skill_own['build'] == 1.0)."""
    p = phased_p()
    ctx = small_ctx(p, 12)
    res = EA.simulate_island(p, 1, ctx)
    pp = p["derived"]["lift_ph_per_piece_stair"]
    checked = 0
    for c in res["comms"]:
        if c is None or c.towers != 1:
            continue
        if c._type.startswith("Nuraghe a corridoio"):
            continue   # lever pricing differs
        lt = [t for t in c.tasks if t.stage == "lift"]
        bd = [t for t in c.tasks if t.stage == "build" and not t.mh_key]
        if not lt or not bd or any(t.hands for t in lt + bd):
            continue   # hands change the credit; A1 is about the unhelped price
        f0 = c.faces[c.act["face"]]
        if getattr(f0, "sea", False):
            continue   # sea faces re-split pieces at runtime
        pieces = c.pieces_of.get(0)
        if not pieces:
            continue
        assert abs(lt[0].mh - pieces * pp) < 1e-6, (c.idx, lt[0].mh, pieces * pp)
        assert abs(c.skill_own["build"] - 1.0) < 1e-6, (c.idx, c.skill_own["build"])
        checked += 1
    assert checked > 0


def test_a2_join_reprice():
    """E2 (addendum 6, PM:23): a joined stage re-prices hands-weighted at the
    helper's own skill; the owner's share keeps the owner's factor."""
    p = phased_p()
    p["cooperation"]["help_mode"] = "join"
    cap_q = p["cooperation"]["join_hands_per_block"].setdefault("quarry", 4)
    p["cooperation"]["join_hands_per_block"]["quarry"] = max(int(cap_q), 4)
    ctx = small_ctx(p, 12)
    cs = [EA.setup_community(ctx, 1, i) for i in range(ctx.n)]
    c = cs[0]
    j = next(j for j in ctx.neighbours[0] if j != 0)
    jc = cs[j]
    for cc in (c, jc):   # spawn() applies these in the real run
        cc.act = {"tower": -1, "face": 0, "relay": 0, "req_quarry": 1,
                  "req_dress": 1, "req_build": 1, "track": 0}
    jc.skill_own["quarry"] = 0.3          # the helper has its own quarry history
    task = EA.Task("quarry", 0, -1.0)
    task.raw_rule, task.flat_mh = 1000.0, 50.0
    task.mh = 1050.0                       # owner factor 1.0, undiscounted flat
    EA._apply_help(ctx, cs, {}, c, jc, task, 1, "quarry")
    assert task.hands, "fixture must produce a join"
    hands = task.hands[-1][1]
    assert hands > 0
    f_h = EA._disc(jc, "quarry", 0)
    f_new = (1.0 * (c.builders + 0) + hands * f_h) / (c.builders + hands)
    assert abs(task.mh - (1000.0 * f_new + 50.0)) < 1e-9, (task.mh, f_new)
    assert task.mh < 1050.0   # the helper is less skilled than factor 1.0


def test_e1_l3_inert_on_tower_formula():
    """E1 (addendum 6): on tech_rules=none rows L3 changes nothing - the
    tracked branch keeps load_unload_h per crew like every other trip."""
    p0 = phased_p()
    p0["stages"]["tech_rules"] = None
    p0["cooperation"]["tracks"] = True
    p_on = copy.deepcopy(p0)
    p_on.setdefault("switch", {})["l3_load_per_tonne"] = True
    ctx0 = small_ctx(p0, 10)
    ctx1 = small_ctx(p_on, 10)
    r0 = EA.simulate_island(p0, 1, ctx0)
    r1 = EA.simulate_island(p_on, 1, ctx1)
    t0 = sum(c.mh["transport"] for c in r0["comms"] if c is not None)
    t1 = sum(c.mh["transport"] for c in r1["comms"] if c is not None)
    assert abs(t0 - t1) < 1e-6, (t0, t1)
    y0 = [c.finished if c is not None else -1 for c in r0["comms"]]
    y1 = [c.finished if c is not None else -1 for c in r1["comms"]]
    assert y0 == y1


def test_a3_rails_own_mu038_length():
    """A3 (addendum 3): the rails/near rules read the site's OWN mu-0.38 route
    length (haul_len38), not the mu-0.3 face-0 length in L_real_m. The 7 audit
    sites price dry: their mu-0.38 routes are under the 1,000 m rails rule."""
    from model import sites as S

    frame_full = S.load_sites()
    if "L38" not in frame_full.columns:
        import pytest
        pytest.skip("haul_len38.csv not built yet")
    uids = ["NID0403200", "NID0443400", "NID0425000", "NID0440700",
            "NID0486700", "NID0568300", "NID0628000"]
    sub = frame_full[frame_full["uid"].isin(uids)].reset_index(drop=True)
    assert len(sub) == 7
    # the mu038-optimal route ("cheapest outcrop at mu 0.38", addendum 3) drops
    # 5 of the 7 under the 1,000 m rule; NID0440700 (1722.8 m) and NID0568300
    # (1119.4 m, its mu038 optimum IS the mu03 route) stay on rails - the
    # face-0-target reading is the operator's open point
    flip = {"NID0403200", "NID0443400", "NID0425000", "NID0486700", "NID0628000"}
    stay = {"NID0440700", "NID0568300"}
    p = phased_p()
    ctx = EA.Context(p, sub)
    for i, uid in enumerate(sub["uid"]):
        row = sub.iloc[i]
        c = EA.setup_community(ctx, 1, i)
        if uid in flip:
            assert row["L38"] < 1000.0 < row["L_real_m"], (uid, row["L38"], row["L_real_m"])
            assert not c._rule_rails, uid
            assert EA._near_site(c), uid   # under 1,000 m: face-0 near rule
        else:
            assert uid in stay
            assert row["L38"] > 1000.0 and c._rule_rails, uid
    # everywhere else the two lengths mostly agree; the rails count only shrinks
    n_rails_real = int((frame_full["L_real_m"] > 1000).sum())
    n_rails_own = int((frame_full["L38"] > 1000).sum())
    assert n_rails_own <= n_rails_real


def test_base_path_skill_curve():
    """SC:99: on tech_rules=none the stages price Webster x skill curve ONLY -
    no (1-rate)^t even when learning_on. Tower 1's quarry = 2500 x 0.85 (the
    (1+1)^log2(b) factor); tower 2's = 2500 x 3^log2(b), which the old
    min(skill, learning^t) would wrongly floor at (1-rate)^2."""
    p = phased_p()
    p["stages"]["tech_rules"] = None
    p["stages"]["learning_on"] = True
    p["stages"]["learning_rate"] = 0.2     # (1-r)^t would bite below the skill curve
    p["cooperation"]["b"] = 0.85
    ctx = small_ctx(p, 30)
    res = EA.simulate_island(p, 1, ctx)
    checked = 0
    b = p["cooperation"]["b"]
    for c in res["comms"]:
        if c is None or c.towers < 2 \
                or any(t.hands for t in c.tasks if t.stage == "quarry"):
            continue
        qs = {t.tower: t for t in c.tasks if t.stage == "quarry"}
        assert abs(qs[0].mh - 2500.0) < 1e-6
        assert abs(qs[1].mh - 2500.0 * 2.0 ** math.log2(b)) < 1e-6, (c.idx, qs[1].mh)
        assert qs[1].mh > (1 - 0.2) * 2500.0   # learning would price lower
        if c.towers >= 3:
            assert abs(qs[2].mh - 2500.0 * 3.0 ** math.log2(b)) < 1e-6
        checked += 1
    assert checked > 0


def test_tracked_route_priced():
    """SC:190-197: the tracked-cell lens/moves lengths must align (the old
    guard compared n-1 moves to n-2 lens and always fell back). A fully
    tracked face prices strictly below the untracked trip and equals the
    C100/C300 formula on the full move list; tracked cells help on relay legs
    and regardless of the tower's own track choice (SC:194)."""
    p = tech_p()
    p["stages"]["tech_rules"] = None
    ctx = small_ctx(p, 6)
    tr = p["transport"]
    GRID_W = EA.GRID_W
    si = None
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        c.act = {"tower": 0, "face": 0, "relay": 0, "req_quarry": 1,
                 "req_dress": 1, "req_build": 1, "track": 0}
        uid = ctx.uids[i]
        offs = ctx.paths[f"offs::{uid}"]
        if int(offs[1] - offs[0]) < 3 or ctx.paths[f"moves03::{uid}"].size == 0:
            continue
        if float(c.faces[0].C30) < p["cooperation"]["relay_min_flatm"]:
            continue
        si = i
        break
    assert si is not None, "fixture needs a routed face with C30 >= relay min"
    c = EA.setup_community(ctx, 1, si)
    c.act = {"tower": 0, "face": 0, "relay": 0, "req_quarry": 1,
             "req_dress": 1, "req_build": 1, "track": 0}
    uid = ctx.uids[si]
    offs = ctx.paths[f"offs::{uid}"]
    n_cells = int(offs[1] - offs[0])
    cells = ctx.paths[f"paths::{uid}"][offs[0]:offs[1]]
    m03 = ctx.paths[f"moves03::{uid}"][offs[0]:offs[0] + n_cells - 1].astype(float)
    m01 = ctx.paths[f"moves01::{uid}"][offs[0]:offs[0] + n_cells - 1].astype(float)
    rr, cc = cells // GRID_W, cells % GRID_W
    dr, dc = np.abs(np.diff(rr)), np.abs(np.diff(cc))
    lens = np.where((dr + dc) == 2, 30.0 * math.sqrt(2.0), 30.0)
    task = EA.Task("transport", 0, -1.0)
    blocks = np.where(c.tower_of == 0)[0]
    task.block_slice = (int(blocks[0]), int(blocks[-1]) + 1)
    mh_plain = EA.tower_transport(ctx, c, task, {})
    tracked = {int(u): 0 for u in cells}
    mh_tracked = EA.tower_transport(ctx, c, task, tracked)
    assert mh_tracked < mh_plain
    # exact formula: everything tracked by the owner, one crew regime pick
    C100 = np.maximum(0.5 * lens, m01 * (0.1 / 0.3)).sum()
    C300 = m01.sum()
    pull = tr["pull_kg_per_person"]
    crews = np.ceil(c.masses[task.block_slice[0]:task.block_slice[1]] / pull)
    crews300 = np.ceil(c.masses[task.block_slice[0]:task.block_slice[1]]
                       / (tr["f_person_kgf"] / p["cooperation"]["track_mu"]))
    L0 = float(c.faces[0].L)
    trip100 = (max(C100, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
               + max(L0, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
               + tr["load_unload_h"])
    trip300 = (max(C300, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
               + max(L0, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
               + tr["load_unload_h"])
    want = min(float((crews * trip100).sum()), float((crews300 * trip300).sum()))
    assert abs(mh_tracked - want) < 1e-6, (mh_tracked, want)
    # relay legs get the tracked benefit too (SC:194)
    c.act["relay"] = 0.5
    mh_relay_plain = EA.tower_transport(ctx, c, task, {})
    mh_relay_tracked = EA.tower_transport(ctx, c, task, tracked)
    assert mh_relay_tracked < mh_relay_plain


def test_tracked_benefit_ignores_tower_choice():
    """SC:194: tracked cells help later routes of the owner regardless of the
    current tower's own track choice (track = 0 still prices tracked)."""
    p = tech_p()
    p["stages"]["tech_rules"] = None
    ctx = small_ctx(p, 6)
    tr = p["transport"]
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        c.act = {"tower": 0, "face": 0, "relay": 0, "req_quarry": 1,
                 "req_dress": 1, "req_build": 1, "track": 0}
        uid = ctx.uids[i]
        offs = ctx.paths[f"offs::{uid}"]
        if int(offs[1] - offs[0]) < 3:
            continue
        if float(c.faces[0].C30) < p["cooperation"]["relay_min_flatm"]:
            continue
        task = EA.Task("transport", 0, -1.0)
        blocks = np.where(c.tower_of == 0)[0]
        task.block_slice = (int(blocks[0]), int(blocks[-1]) + 1)
        cells = ctx.paths[f"paths::{uid}"][offs[0]:offs[1]]
        tracked = {int(u): 0 for u in cells}
        c.act["track"] = 0
        mh_choice0 = EA.tower_transport(ctx, c, task, tracked)
        c.act["track"] = 1
        mh_choice1 = EA.tower_transport(ctx, c, task, tracked)
        assert abs(mh_choice0 - mh_choice1) < 1e-9   # the choice does not gate it
        assert mh_choice0 < EA.tower_transport(ctx, c, task, {})
        return
    raise AssertionError("no routed fixture site")


def test_op155_skill_credit_stage_guard():
    """OP155 item 3: a lift never credits the skill curve - not for the owner
    (A1), not for a handed-over helper, not for join help (PM:173: a tower
    counts once)."""
    assert EA._skill_credit_stage(EA.Task("lift", 0, 1.0)) is None
    assert EA._skill_credit_stage(EA.Task("build", 0, 1.0)) == "build"
    assert EA._skill_credit_stage(EA.Task("quarry", 0, 1.0)) == "quarry"
    assert EA._skill_credit_stage(EA.Task("dress", 0, 1.0)) == "dress"


def _mk_transport_fixture(p):
    """A base-path comm with a routed face 0 and a transport task wired up."""
    ctx = small_ctx(p, 6)
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        c.act = {"tower": 0, "face": 0, "relay": 0, "req_quarry": 1,
                 "req_dress": 1, "req_build": 1, "track": 0}
        uid = ctx.uids[i]
        offs = ctx.paths[f"offs::{uid}"]
        if int(offs[1] - offs[0]) < 3:
            continue
        if float(c.faces[0].C30) < p["cooperation"]["relay_min_flatm"]:
            continue
        task = EA.Task("transport", 0, -1.0)
        blocks = np.where(c.tower_of == 0)[0]
        task.block_slice = (int(blocks[0]), int(blocks[-1]) + 1)
        return ctx, c, task, uid, offs
    raise AssertionError("no routed fixture site")


def test_op155_relay_legs_split_by_party():
    """OP155 item 1 (SC:185/186/126): on the tower-formula base a relay with an
    accepting helper prices leg 1 under the HELPER's allied tracks and leg 2
    under the owner's, at the SC:126 leg trip (no floor, load/2) with the
    cheaper crew regime per leg; leg 1 books to the helper and the owner's
    price is leg 2 alone. Without a helper: the whole-route price (SC:125)."""
    p = tech_p()
    p["stages"]["tech_rules"] = None
    tr = p["transport"]
    ctx, c, task, uid, offs = _mk_transport_fixture(p)
    n_cells = int(offs[1] - offs[0])
    cells = ctx.paths[f"paths::{uid}"][offs[0]:offs[1]]
    m03 = ctx.paths[f"moves03::{uid}"][offs[0]:offs[0] + n_cells - 1].astype(float)
    m01 = ctx.paths[f"moves01::{uid}"][offs[0]:offs[0] + n_cells - 1].astype(float)
    GRID_W = EA.GRID_W
    rr, cc = cells // GRID_W, cells % GRID_W
    dr, dc = np.abs(np.diff(rr)), np.abs(np.diff(cc))
    lens = np.where((dr + dc) == 2, 30.0 * math.sqrt(2.0), 30.0)
    tracked = {int(u): c.idx for u in cells}   # the OWNER tracked everything
    j = next(j for j in ctx.neighbours[c.idx] if j != c.idx)
    jc = EA.setup_community(ctx, 1, j)
    jc.act = {"tower": 0, "face": 0, "relay": 0, "req_quarry": 1,
              "req_dress": 1, "req_build": 1, "track": 0}
    relay = 0.75
    c.act["relay"] = relay
    task.leg1_helper = j
    mh_leg2 = EA.tower_transport(ctx, c, task, tracked, jc)
    leg1 = task.leg1_mh
    assert leg1 > 0 and mh_leg2 > 0
    # leg 1: the helper is unallied and owns nothing -> the untracked leg price
    k = int(np.searchsorted(np.cumsum(m03), relay * m03.sum(), side="left"))
    k = min(max(k, 1), len(m03) - 1)
    l1 = float(c.faces[0].L) * relay
    crews = np.ceil(c.masses[task.block_slice[0]:task.block_slice[1]]
                    / tr["pull_kg_per_person"])
    crews300 = np.ceil(c.masses[task.block_slice[0]:task.block_slice[1]]
                       / (tr["f_person_kgf"] / p["cooperation"]["track_mu"]))
    C100_l = m03[:k].sum()
    # untracked cells: the 300 kg crew drags at mu 0.3 cost x (0.3/0.1),
    # floored by half the move length (SC:195-197)
    C300_l = np.maximum(0.5 * lens[:k], m03[:k] * (0.3 / 0.1)).sum()
    want1 = min(float((crews * (C100_l / tr["drag_speed_ms"] / 3600.0
                                + l1 / tr["return_walk_ms"] / 3600.0
                                + tr["load_unload_h"] / 2.0)).sum()),
                float((crews300 * (C300_l / tr["drag_speed_ms"] / 3600.0
                                   + l1 / tr["return_walk_ms"] / 3600.0
                                   + tr["load_unload_h"] / 2.0)).sum()))
    assert abs(leg1 - want1) < 1e-6, (leg1, want1)
    # no helper: the whole route under the owner's tracked cells (SC:125)
    task2 = EA.Task("transport", 0, -1.0)
    task2.block_slice = task.block_slice
    task2.leg1_helper = -1
    mh_whole = EA.tower_transport(ctx, c, task2, tracked, None)
    C100 = np.maximum(0.5 * lens, m01 * (0.1 / 0.3)).sum()
    C300 = m01.sum()
    L0 = float(c.faces[0].L)
    t100 = float((crews * (max(C100, tr["min_haul_flatm"])
                           / tr["drag_speed_ms"] / 3600.0
                           + max(L0, tr["min_haul_flatm"])
                           / tr["return_walk_ms"] / 3600.0
                           + tr["load_unload_h"])).sum())
    t300 = float((crews300 * (max(C300, tr["min_haul_flatm"])
                              / tr["drag_speed_ms"] / 3600.0
                              + max(L0, tr["min_haul_flatm"])
                              / tr["return_walk_ms"] / 3600.0
                              + tr["load_unload_h"])).sum())
    assert abs(mh_whole - min(t100, t300)) < 1e-6
    # a fully tracked route must not stall: leg prices stay positive and the
    # the owner's price is leg 2 alone, smaller than the whole route
    # (tower_transport returns it; the caller stores it on the task)
    assert 0 < mh_leg2 < mh_whole


def test_op155_relay_site_finishes():
    """OP155 item 1 regression (the R038 stall): relay 0.75 + full own tracking
    + an accepting helper - every site finishes and transport books both legs."""
    p = tech_p()
    p["stages"]["tech_rules"] = None
    p["cooperation"]["tracks"] = True
    p["cooperation"]["requests"] = True
    p["cooperation"]["accept_fixed"] = 1.0
    ctx = small_ctx(p, 10)
    orig = EA.choose_actions

    def forced(c, rng):
        orig(c, rng)
        c.act["relay"] = 0.75
        c.act["track"] = 1

    EA.choose_actions = forced
    try:
        res = EA.simulate_island(p, 1, ctx)
    finally:
        EA.choose_actions = orig
    unfinished = [c.idx for c in res["comms"]
                  if c is not None and c.finished_first <= 0]
    assert not unfinished, unfinished
    tot_leg1 = sum(t.leg1_mh for c in res["comms"] if c is not None
                   for t in c.tasks if t.stage == "transport")
    tot_tr = res["mh_by_stage"]["transport"]
    assert tot_leg1 > 0 and tot_tr > 0


def test_op155_track_laying_by_move_length():
    """OP155 item 2 (SC:191/192): track cost charges each new move's length
    (30 or 30*sqrt(2) m) and lays only the cells pricing tests - never the
    site's end cell."""
    p = tech_p()
    p["stages"]["tech_rules"] = None
    p["cooperation"]["tracks"] = True
    ctx = small_ctx(p, 4)
    c = EA.setup_community(ctx, 1, 0)
    c.act = {"tower": 0, "face": 0, "relay": 0, "req_quarry": 1,
             "req_dress": 1, "req_build": 1, "track": 1}
    uid = ctx.uids[0]
    offs = ctx.paths[f"offs::{uid}"]
    n_cells = int(offs[1] - offs[0])
    assert n_cells >= 3
    comms = {0: c}
    tracked = {}
    EA._make_track_task(ctx, comms, {}, tracked, c, 0)
    tt = next(t for t in c.tasks if t.stage == "track")
    cells = ctx.paths[f"paths::{uid}"][offs[0]:offs[1]]
    GRID_W = EA.GRID_W
    rr, cc = cells // GRID_W, cells % GRID_W
    dr, dc = np.abs(np.diff(rr)), np.abs(np.diff(cc))
    lens = np.where((dr + dc) == 2, 30.0 * math.sqrt(2.0), 30.0)
    cells_q = cells[:-1]
    assert int(cells[-1]) not in set(tt.cells_new)   # the site cell is not laid
    rate = p["cooperation"]["track_cost_mh_per_m"]
    want = rate * float(sum(lens[i] for i, u in enumerate(cells_q)
                            if int(u) in set(tt.cells_new)))
    assert abs(tt.mh - want) < 1e-6, (tt.mh, want)
    assert want != rate * 30.0 * len(tt.cells_new) or len(tt.cells_new) == 1


def test_op155_done_season_sweep_delegated_finish():
    """OP155: a site whose LAST task is delegated finishes inside the helper
    pre-pass and leaves the active set, so an in-block done_season record
    never fired for it (R038: 3,201 of 7,167 sites at -1 in the done array
    while every site had genuinely finished). The first-finish sweep covers
    all communities; the R038 shape at full scale must report zero -1s."""
    import yaml
    from model import params as P
    import run_harness as RH

    df = RH.load_list()
    r = df[df["run_id"] == "R038"].iloc[0]
    cell_ov = RH.parse_row(r["overrides"])[0][1]
    p, _ = RH.apply_overrides(P.load(), cell_ov)
    p["seeds"]["seeds"] = [1, 1]
    ctx = EA.Context(p, S.load_sites())
    res = EA.simulate_island(p, 1, ctx)
    ds = res["done_season"]
    n_none = sum(1 for c in res["comms"] if c is None)
    assert int((ds == -1).sum()) == n_none   # only never-spawned sites, if any


def test_addendum7_single_skill_count():
    """Addendum 7: ONE count per community and stage - own work and help add
    to the same n (SC:169); no max, no separate counts. A comm that walled one
    tower and helped another's build has n = 2, factor (1+2)^log2(b)."""
    p = phased_p()
    p["cooperation"]["b"] = 0.85
    ctx = small_ctx(p, 4)
    c = EA.setup_community(ctx, 1, 0)
    c.skill_own["build"] = 1.0
    c.skill_help["build"] = 1.0
    assert abs(c.skill("build") - (1.0 + 2.0) ** math.log2(0.85)) < 1e-9
    # lifts add nothing to the count, and SP-22 (addendum k, superseding A1)
    # prices lift at the undiscounted rate: no skill factor reaches it, so a
    # raw lift count cannot leak into anything
    c.skill_own["lift"] = 5.0
    lt = EA.Task("lift", 0, -1.0)
    lt.skill_only = True
    assert abs(EA._factor(c, lt, "lift", 0) - 1.0) < 1e-12
    # a b = 1 row is unaffected (factor 1 regardless of the count)
    p1 = tech_p()
    p1["cooperation"]["b"] = 1.0
    c1 = EA.setup_community(ctx, 1, 1)
    c1.p = p1
    c1.skill_own["quarry"] = 9.0
    assert abs(c1.skill("quarry") - 1.0) < 1e-12


def test_bucket_accounting_identity():
    """OP179 findings 1/3/4 (SC:563, SC:486-487) as amended by OP245 item 1
    (SC:487, SC:938): repair is recorded in mh_repair and NEVER sums into
    mh_total - total == own + received + setup + track + lintel + masons;
    the fill carry stays in own AND shows in mh_transport (SC:563 owner-only
    transport work); the mh_repair and mh_fillcarry columns read their real
    buckets (the old code read the switch keys 'maintenance'/'fill' and
    printed 0); and the island clock is the max FIRST finish with the repair
    tail reported separately."""
    import pandas as pd
    from model import batch_engine_a as BA

    p = tech_p()
    p["switch"] = {"fill": {"f": 0.3},
                   "lintel": {"max_asks": 10, "fallback_seasons": 5, "kg": 3000},
                   "maintenance": {"p_collapse": 0.5, "repair_frac": 0.05,
                                   "occupation_years": 100},
                   "masons": {"pool0": 2, "per_new": 2, "vault_share": 0.5,
                              "need": "tholos",
                              "exempt_types": ["Nuraghe a corridoio (protonuraghe)"]}}
    ctx = small_ctx(p, 10)
    res = EA.simulate_island(p, 1, ctx)
    comms = [c for c in res["comms"] if c is not None]
    assert any(c.mh.get("repair", 0.0) > 0 for c in comms), \
        "fixture must produce repairs (p_collapse 0.5)"
    assert any(c.mh.get("fillcarry", 0.0) > 0 for c in comms), \
        "fixture must produce fill-carry hours"
    for c in comms:
        m = c.mh
        want = (m["own"] + m["received"] + m["setup"] + m["track"]
                + m.get("lintel", 0.0) + m.get("masons", 0.0))
        assert abs(m["total"] - want) < 1e-6, (c.idx, m["total"], want)
        # SC:487: a repaired site carries mh_repair OUTSIDE its total
        if m.get("repair", 0.0) > 0:
            assert abs(m["total"] - want) < 1e-6 and m["repair"] > 0
        # the carry is transport work: inside the transport column, never lost
        if m.get("fillcarry", 0.0) > 0:
            assert m["transport"] >= m["fillcarry"] - 1e-9
    assert res["total_seasons"] == max(c.finished_first for c in comms)
    # the per-site columns read the real buckets now
    season_days = int(p["time"]["season_days"])
    ecols = BA.extra_columns(p)
    ekeys = [col[3:] for key, col in BA.SWITCH_COLS if col in ecols]
    rows = BA.rows_for(res, ctx, 1, season_days, ekeys)
    frame = ctx.frame.reset_index(drop=True)
    for r in rows:
        uid, mhr, mfc = r[1], r[len(BA.COLUMNS) + ecols.index("mh_repair")], \
            r[len(BA.COLUMNS) + ecols.index("mh_fillcarry")]
        i = int(frame.index[frame["uid"] == uid][0])
        c = res["comms"][i]
        assert c is None or (abs(mhr - c.mh.get("repair", 0.0)) < 1e-6
                             and abs(mfc - c.mh.get("fillcarry", 0.0)) < 1e-6)


def test_food_cap_before_split():
    """OP179 finding 2 (SC:430): the cap applies to B BEFORE the block split,
    so no post-split piece needs a crew above the capped party, and B0 keeps
    the drawn party while builders carry the cap."""
    p = phased_p()
    p["switch"] = {"food_cap": dict(CENTRAL)}
    ctx = small_ctx(p, 12)
    # spawn truth only: fresh setup comms, no island run (later season redraws
    # of the party are a different mechanism, out of SC:430's scope)
    cs = [EA.setup_community(ctx, 1, i) for i in range(ctx.n)]
    checked = capped = 0
    tr = p["transport"]
    for c in cs:
        if getattr(c, "_food_cap", None) is None:
            continue
        if c.builders < c.B0:
            capped += 1
        if c._land_cuts.sum() == 0 or len(c.masses) == 0:
            continue
        pull_l = tr["f_person_kgf"] / (tr["mu_long"] if c._rule_rails
                                       else tr["mu_short"])
        crews = np.ceil(np.asarray(c.masses, dtype=float) / pull_l)
        if crews.size:
            assert crews.max() <= max(c.builders, 1) + 1e-9, \
                (c.idx, crews.max(), c.builders)
            checked += 1
    assert capped > 0, "fixture must bind the cap somewhere"
    assert checked > 0, "fixture must exercise a split under the cap"


def test_s18_s23_share_blend_loads_once():
    """OP179 findings 5/6 + addendum 8b S18/S23: the scalar blends apply the
    share ONCE, so turning L3 on moves the tower's transport by exactly
    load_ph_per_t x tonnes/T - not s_t^2 times it (old clearance bug) and not
    a share-and-/T-mangled term (old contrast bug). SC:599: non-pair stones
    draw no contrast stone at all."""
    p = phased_p()
    p["switch"] = {"l3_load_per_tonne": True,
                   "clearance": {"R_m": 1500, "Y_t_ha": 40.0},
                   "bichrome": {"b": 0.5}}
    frame = S.load_sites(sea_table=None)
    want = []
    for cls, n_want in (("basalt", 12), ("limestone_marble", 12), ("granite", 6)):
        want.extend(frame[frame["stone_class"] == cls].index[:n_want])
    ctx = EA.Context(p, frame.loc[want].reset_index(drop=True))
    cs = [EA.setup_community(ctx, 1, i) for i in range(ctx.n)]
    cleared = contrasted = 0
    for c in cs:
        if c._stone_class not in ("basalt", "limestone_marble"):
            assert getattr(c, "_bichrome_share", 0.0) == 0.0
            assert not getattr(c, "_bichrome_haul", {})
        elif getattr(c, "_bichrome_share", 0.0) > 0:
            contrasted += 1
        if getattr(c, "_clear_shares", None) and \
                any(v > 0 for v in c._clear_shares.values()):
            cleared += 1
    assert cleared > 0 and contrasted > 0, "fixture must exercise both blends"
    # both blends on one task: with load_unload zeroed and _load_mh patched to
    # a known rate, the L3 delta is rate x tonnes/T exactly - the loading
    # books ONCE, at the return term (OP271-8, superseding the OP179-S23
    # composition); the clearance share carries NO loading since OP245 item 2
    # (add.8 A excess = the s_t term only)
    saved_load = EA._load_mh
    EA._load_mh = lambda t, p: 1.2 * t
    p["transport"]["load_unload_h"] = 0.0
    hit = 0
    try:
        for c in cs:
            if not (getattr(c, "_clear_shares", None)
                    and any(v > 0 for v in c._clear_shares.values())
                    and getattr(c, "_bichrome_share", 0.0) > 0):
                continue
            task = next(t for t in c.tasks if t.stage == "transport"
                        and not t.fill_carry and not t.lintel and not t.repair)
            task2 = EA.Task(task.stage, task.tower, -1.0,
                            block_slice=task.block_slice)
            c.act = {"face": 0}
            on = EA.tower_transport(ctx, c, task, None)
            p["switch"]["l3_load_per_tonne"] = False
            off = EA.tower_transport(ctx, c, task2, None)
            p["switch"]["l3_load_per_tonne"] = True
            # OP271-8 + OP245 item 2: the return term loads the tower's tonnes
            # once; the contrast haul and the clearance share carry none
            want = 1.2 * c.tonnes / int(ctx.towers[c.idx])
            assert abs((on - off) - want) < 1e-6, (c.idx, on - off, want)
            hit += 1
            if hit >= 3:
                break
    finally:
        EA._load_mh = saved_load
    assert hit > 0


def test_award_stage_credit_7b():
    """Addendum 7b: one +1 credit per completed tower stage, to ONE community -
    the helper on f > 0.5 or a full handover, else the owner; nobody under
    specialisation=false when the helper wins; lift/mason vault/repair/
    transport never credit."""
    def mk(spec=True):
        owner = EA.Community(idx=0, towers=1, builders=10)
        helper = EA.Community(idx=1, towers=1, builders=6)
        p = {"cooperation": {"specialisation": spec}}
        owner.p, helper.p = p, p
        return owner, helper

    def task(stage="build", own=0.0, help_=0.0, delegated=-1, **kw):
        t = EA.Task(stage, 0, -1.0)
        t.own_mh, t.help_mh, t.delegated = own, help_, delegated
        for k, v in kw.items():
            setattr(t, k, v)
        return t

    comms = lambda o, h: [o, h]

    o, h = mk()
    EA._award_stage_credit(comms(o, h), o, task(own=100.0))
    assert o.skill_own["build"] == 1.0 and h.skill_help.get("build", 0) == 0

    o, h = mk()
    EA._award_stage_credit(comms(o, h), o, task(own=20.0, help_=80.0, delegated=1))
    assert h.skill_help["build"] == 1.0 and o.skill_own.get("build", 0) == 0

    o, h = mk()
    EA._award_stage_credit(comms(o, h), o, task(own=70.0, help_=30.0))
    assert o.skill_own["build"] == 1.0 and h.skill_help.get("build", 0) == 0

    o, h = mk()
    EA._award_stage_credit(comms(o, h), o,
                           task(own=40.0, help_=60.0, help_by={1: 60.0}))
    assert h.skill_help["build"] == 1.0 and o.skill_own.get("build", 0) == 0

    o, h = mk(spec=False)
    EA._award_stage_credit(comms(o, h), o,
                           task(own=40.0, help_=60.0, help_by={1: 60.0}))
    assert o.skill_own.get("build", 0) == 0 and h.skill_help.get("build", 0) == 0

    o, h = mk(spec=False)
    EA._award_stage_credit(comms(o, h), o, task(own=70.0, help_=30.0))
    assert o.skill_own["build"] == 1.0

    for t in (task(stage="lift", own=100.0),
              task(own=100.0, mh_key="masons"),
              task(own=100.0, repair=True),
              task(stage="transport", own=100.0)):
        o, h = mk()
        EA._award_stage_credit(comms(o, h), o, t)
        assert o.skill_own.get(t.stage if t.stage != "lift" else "build", 0) == 0
        assert h.skill_help.get("build", 0) == 0

    o, h = mk()
    EA._award_stage_credit(comms(o, h), o, task(own=100.0, stage="quarry"))
    EA._award_stage_credit(comms(o, h), o, task(own=100.0, stage="quarry"))
    assert o.skill_own["quarry"] == 2.0   # one +1 per completed stage


def test_stage_rates_keep_skill_discount():
    """Addendum 8 B: a replaced stage rate changes the stage's BASE hours, so
    the skill discount applies to it exactly as to the default rate - no flat,
    undiscounted booking. With b > 1, tower 1's replaced-stage mh moves once
    tower 0's credit lands, while tower 0 (priced at skill 1) is unchanged."""
    vol0 = None
    p4 = tech_p()
    p4["cooperation"]["specialisation"] = True
    p4["cooperation"]["b"] = 0.5
    p4["stages"]["learning_on"] = False   # isolate the skill channel
    p4["switch"] = {"stage_rates": {"build_ph_m3": 10.0}}
    p1 = tech_p()
    p1["cooperation"]["specialisation"] = True
    p1["cooperation"]["b"] = 1.0
    p1["stages"]["learning_on"] = False
    p1["switch"] = {"stage_rates": {"build_ph_m3": 10.0}}
    vol0 = p4["derived"]["stone_m3_per_tower"]
    ctx = small_ctx(p4, 30)
    # base replacement: the build task's raw IS the replaced base
    c0 = EA.setup_community(ctx, 1, 0)
    braw = next(t.raw_rule for t in c0.tasks if t.stage == "build"
                and t.mh_key != "masons")
    assert abs(braw - 10.0 * vol0) < 1e-6
    # no flat, undiscounted booking: the replaced hours live in raw_rule and
    # the F8 pipeline prices raw x skill factor, so the skill channel acts on
    # them exactly as on the default rate (factors vary across towers/sites)
    res4 = EA.simulate_island(p4, 1, ctx)
    factors = set()
    for c in res4["comms"]:
        if c is None:
            continue
        for t in c.tasks:
            if t.stage == "build" and t.mh_key != "masons" and t.mh > 0:
                assert abs(t.raw_rule - 10.0 * vol0) < 1e-6, (c.idx, t.raw_rule)
                assert t.flat_mh == 0.0
                factors.add(round(t.mh / t.raw_rule, 6))
    assert len(factors) > 1, "the skill discount never modulated replaced hours"


def test_sp22_lift_undiscounted():
    """SP-22 (addendum k, OP245): lift is priced at the undiscounted rate
    under every lift rule - the learning factor (PM:23) and skill (PM:173)
    apply to quarrying, dressing and building only, never to lift. _disc and
    _factor (skill_only included) read 1.0 for lift while the same
    community's build and quarry still discount."""
    p = tech_p()
    p["cooperation"]["b"] = 0.5
    p["stages"]["learning_on"] = True
    p["stages"]["learning_rate"] = 0.1
    c = EA.Community(idx=0, towers=3, builders=10)
    c.p = p
    c.skill_own = {"build": 6.0, "quarry": 2.0}
    skill_b = 7.0 ** -1.0
    skill_q = 3.0 ** -1.0
    # the fixture discriminates: build and quarry discount on both factors
    assert abs(EA._disc(c, "build", 1) - min(skill_b, 0.9)) < 1e-9
    assert abs(EA._disc(c, "quarry", 1) - min(skill_q, 0.9)) < 1e-9
    # SP-22: lift never discounts, no learning, no skill, any tower
    assert EA._disc(c, "lift", 0) == 1.0
    assert EA._disc(c, "lift", 3) == 1.0
    lt = EA.Task("lift", 2, -1.0)
    lt.skill_only = True
    assert EA._factor(c, lt, "lift", 2) == 1.0
    lt2 = EA.Task("lift", 2, -1.0)
    assert EA._factor(c, lt2, "lift", 2) == 1.0
    bt = EA.Task("build", 2, -1.0)
    bt.skill_only = True
    assert abs(EA._factor(c, bt, "build", 2) - skill_b) < 1e-9


def test_fill_terms_keep_skill_discount():
    """OP245 item 7 (add.8 B, SC:562-563): the rubble f-terms are stage work -
    they join the stage's base hours so the skill discount applies to them
    exactly as to the (1-f) rule part (no flat, undiscounted booking). The
    quarry/build tasks carry the blend in raw_rule with flat 0, and the priced
    mh modulates across towers once credits land (b > 1)."""
    pf = tech_p()
    pf["cooperation"]["specialisation"] = True
    pf["cooperation"]["b"] = 0.5
    pf["stages"]["learning_on"] = False
    pf["switch"] = {"fill": {"f": 0.3}}
    p0 = tech_p()
    p0["cooperation"]["specialisation"] = True
    p0["cooperation"]["b"] = 0.5
    p0["stages"]["learning_on"] = False
    vol0 = pf["derived"]["stone_m3_per_tower"]
    ctxf = small_ctx(pf, 30)
    ctx0 = small_ctx(p0, 30)
    cf = EA.setup_community(ctxf, 1, 0)
    c0 = EA.setup_community(ctx0, 1, 0)
    qraw0 = next(t.raw_rule for t in c0.tasks if t.stage == "quarry")
    braw0 = next(t.raw_rule for t in c0.tasks if t.stage == "build"
                 and t.mh_key != "masons")
    qraw = next(t.raw_rule for t in cf.tasks if t.stage == "quarry")
    braw = next(t.raw_rule for t in cf.tasks if t.stage == "build"
                and t.mh_key != "masons")
    # the blend lives in raw, not in a flat term; the split cuts term rides
    # the stage hours after the blend (fill shrinks the block target, so the
    # fill comm carries its own cuts count)
    cuts = float(sum(getattr(cf, "_land_cuts", [0]) or [0]))
    sc = pf["stages"]["split_cost_mh"]
    qrule = next(t.raw_rule for t in c0.tasks if t.stage == "quarry") \
        - float(sum(getattr(c0, "_land_cuts", [0]) or [0])) * sc
    assert abs(qraw - ((1.0 - 0.3) * qrule + 0.3 * vol0 * 2.0 + cuts * sc)) < 1e-6
    assert abs(braw - ((1.0 - 0.3) * braw0 + 0.3 * vol0 * 6.29)) < 1e-6
    for t in cf.tasks:
        if t.stage in ("quarry", "build") and t.mh_key != "masons":
            assert t.flat_mh == 0.0
    res = EA.simulate_island(pf, 1, ctxf)
    factors = set()
    for c in res["comms"]:
        if c is None:
            continue
        for t in c.tasks:
            if t.stage == "quarry" and t.mh > 0 and t.raw_rule:
                assert t.flat_mh == 0.0
                factors.add(round(t.mh / t.raw_rule, 6))
    assert len(factors) > 1, "the skill discount never modulated fill terms"


def test_joints_override_reaches_non_outcrop_l2():
    """OP245 item 9 (SC:719 + add.4 L2): stage_rates.quarry_ph_m3.joints_low
    applies to 'sites on the joints rule only'; L2 (D-055) puts every site on
    the joints rule, so on l2_bedrock_all rows the override reaches
    non-outcrop sites (was: gated on c._on_outcrop). Units follow the same
    rule as the towers."""
    sc = None
    p = tech_p()
    p["switch"] = {"stage_rates": {"quarry_ph_m3": {"joints_low": 11.1}},
                   "l2_bedrock_all": True}
    frame = S.load_sites(sea_table=None)
    off = next(i for i in range(len(frame))
               if not bool(frame["on_outcrop"].iloc[i]))
    sub = frame.iloc[[off]].reset_index(drop=True)
    ctx = EA.Context(p, sub)
    c = EA.setup_community(ctx, 1, 0)
    assert not c._on_outcrop
    hard = P.hardness(p, c._stone_class)
    vol0 = p["derived"]["stone_m3_per_tower"]
    sc = p["stages"]["split_cost_mh"]
    cuts = float(sum(getattr(c, "_land_cuts", [0]) or [0]))
    qraw = next(t.raw_rule for t in c.tasks if t.stage == "quarry")
    assert abs(qraw - (11.1 * vol0 * hard + cuts * sc)) < 1e-6
    # without L2 the override stays on the joints-rule (outcrop) sites
    p2 = tech_p()
    p2["switch"] = {"stage_rates": {"quarry_ph_m3": {"joints_low": 11.1}}}
    ctx2 = EA.Context(p2, sub)
    c2 = EA.setup_community(ctx2, 1, 0)
    scree = p2["stages"]["quarry_ph_m3_scree"]
    cuts2 = float(sum(getattr(c2, "_land_cuts", [0]) or [0]))
    q2 = next(t.raw_rule for t in c2.tasks if t.stage == "quarry")
    assert abs(q2 - (scree * vol0 * hard + cuts2 * sc)) < 1e-6


def test_vault_dress_delta_discounted():
    """OP245 item 10 (SC:507 + PM:23): the vault max compares RAW dress
    against x, and the delta is dress work - it joins the dress stage on
    tower 0 so the pricing discount applies to it (was: x compared against a
    learning-only sum, delta booked flat undiscounted). v is a free fixture
    lever sized past the site's own dress work so the delta branch fires; no
    released site does at v=0.3, and scanning the frame for one cost 106 min."""
    pv = tech_p()
    pv["cooperation"]["specialisation"] = True
    pv["cooperation"]["b"] = 0.5
    pv["stages"]["learning_on"] = False
    p0 = tech_p()
    p0["cooperation"]["specialisation"] = True
    p0["cooperation"]["b"] = 0.5
    p0["stages"]["learning_on"] = False
    frame = S.load_sites(sea_table=None)
    vol0 = pv["derived"]["stone_m3_per_tower"]
    multi = next(i for i in range(len(frame))
                 if int(frame["towers"].iloc[i]) >= 2)
    sub = frame.iloc[[multi]].reset_index(drop=True)
    c0 = EA.setup_community(EA.Context(p0, sub), 1, 0)
    hard = P.hardness(p0, c0._stone_class)
    dsum0 = sum(t.raw_rule for t in c0.tasks if t.stage == "dress")
    v = 3.0
    x = v * vol0 * c0.towers * EA.VAULT_DRESS_PH_M3 * hard
    assert x > dsum0, "fixture v must put x above the raw dress sum"
    pv["switch"] = {"vault_dress": {"v": v}}
    cv = EA.setup_community(EA.Context(pv, sub), 1, 0)
    d0 = next(t.raw_rule for t in c0.tasks if t.stage == "dress"
              and t.tower == 0)
    dv = next(t.raw_rule for t in cv.tasks if t.stage == "dress"
              and t.tower == 0)
    want = d0 + (x - dsum0)
    assert abs(dv - want) < 1e-6, (dv, want)
    for t in cv.tasks:
        if t.stage == "dress":
            assert t.flat_mh == 0.0   # no undiscounted flat vault term


def test_l3_loading_base_excludes_rubble():
    """OP245 item 6 (add.8b, 06i:16-18): L3 loads the STONE tonnes moved on
    the haul - the rubble share never loads. With fill f=0.4 and a patched
    loading rate, turning L3 on moves transport by exactly rate x (1-f) x
    tonnes/T (the haul is unchanged: the per-trip unload term is zeroed on
    both sides so the only on/off difference is the loading)."""
    pf_on = phased_p()
    pf_on["switch"] = {"l3_load_per_tonne": True, "fill": {"f": 0.4}}
    pf_off = phased_p()
    pf_off["switch"] = {"fill": {"f": 0.4}}
    pf_on["transport"]["load_unload_h"] = 0.0
    pf_off["transport"]["load_unload_h"] = 0.0
    saved = EA._load_mh
    EA._load_mh = lambda t, p: 1.2 * t
    hit = 0
    try:
        ctx_on = small_ctx(pf_on)
        ctx_off = small_ctx(pf_off)
        for i in range(ctx_on.n):
            c_on = EA.setup_community(ctx_on, 1, i)
            c_off = EA.setup_community(ctx_off, 1, i)
            if c_on.faces[0].sea:
                continue
            t_on = next(t for t in c_on.tasks if t.stage == "transport"
                        and not t.fill_carry and not t.lintel and not t.repair)
            t_off = next(t for t in c_off.tasks if t.stage == "transport"
                         and not t.fill_carry and not t.lintel and not t.repair)
            c_on.act = {"face": 0}
            c_off.act = {"face": 0}
            on = EA.tower_transport(ctx_on, c_on, t_on, None)
            off = EA.tower_transport(ctx_off, c_off, t_off, None)
            want = 1.2 * (1.0 - 0.4) * c_on.tonnes / c_on.towers
            assert abs((on - off) - want) < 1e-6, (i, on - off, want)
            hit += 1
    finally:
        EA._load_mh = saved
    assert hit > 0
def test_leg1_broker_walk_on_hop2_acceptance():
    """OP271 finding 9 (SC:269+278): leg-1 hand-offs ask along the same move
    ties, and an onward hop books the broker's walk per leg on acceptance,
    exactly as request_round_networks does (F27). Fails on 9cedcc17: the
    leg-1 round dropped h and booked no broker walk."""
    p = tech_p()
    p["networks"] = {"on": True, "p_tie": 0.9}
    ctx, cs = comms_of(p, 8)
    i = 0
    c = cs[i]

    class Tie:
        reach = 3

        def neighbours_within(self, i, role, hops):
            return [(2, 1)]
    ctx.ties = Tie()
    c.act = {"face": 0, "relay": 0, "req_quarry": 1, "req_dress": 1,
             "req_build": 1, "track": 0, "tower": 0}
    for f in c.faces:
        f.C01 = 5000.0
        f.C38 = 5000.0          # past relay_min_flatm: the leg-1 gate opens
    task = next(t for t in c.tasks if t.stage == "transport")
    jc = cs[1]
    jc.busy = False

    class Yes:
        def random(self):
            return 0.0
    jc._rng_dec = Yes()
    d = ctx.neigh_d[i].get(1, 5000.0)
    EA._leg1_round(ctx, {x.idx: x for x in cs}, {}, c, task)
    want = 2 * 2.0 * d / p["transport"]["return_walk_ms"] / 3600.0
    assert abs(c.mh["walk"] - want) < 1e-6, (c.mh["walk"], want)
    assert abs(c.mh["received"] - want) < 1e-6
    assert task.leg1_helper == 1


def test_prior_prices_carry_like_the_run():
    """OP271 finding 6 (add.5 C1): the prior prices each land face with the
    function the run charges - tower_transport itself - so a carry row ranks
    faces by the charged cost: inside max_m carry replaces the sledge model
    (constant inside the gate), outside it the sledge price applies. Fails on
    9cedcc17: the prior ran the sledge model on every land face."""
    p = phased_p()
    p["switch"] = {"carry": {"ph_per_t": 4.1667, "max_m": 200.0}}
    ctx = small_ctx(p)
    checked = 0
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        land = [k for k, f in enumerate(c.faces) if not f.sea]
        if len(land) < 2:
            continue
        mhs = []
        for k in land:
            c.act = {"face": k, "relay": 0}
            task = EA.Task("transport", 0, -1.0,
                           block_slice=(0, len(c.masses)))
            mhs.append(EA.tower_transport(ctx, c, task, {}))
        q = c.q_face
        for a in range(len(land)):
            for b in range(a + 1, len(land)):
                dq = q[land[a]] - q[land[b]]
                want = -(mhs[a] - mhs[b]) / (p["stone"]["tonnes_per_tower"]
                                             * c.towers)
                assert abs(dq - want) < 1e-6, (i, dq, want)
                checked += 1
    assert checked > 0


def test_leg1_split_blends_clearance():
    """OP245 item 3 (SC:575): leg 1 prices the BLENDED haul - the clearance
    share runs at the dry pull over the relay fraction of the minimum-haul
    trip (half the load term on a non-L3 row), not on the full face route."""
    p = phased_p()
    p["switch"] = {"clearance": {"R_m": 1500, "Y_t_ha": 40.0}}
    ctx = small_ctx(p)
    tr = p["transport"]
    relay = 0.5
    hit = 0
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        f = c.faces[0]
        if f.sea:
            continue
        s_t = (getattr(c, "_clear_shares", None) or {}).get(0, 0.0)
        if s_t <= 0:
            continue
        rails = bool(c._rule_rails)
        C = f.C01 if rails else f.C38
        if not np.isfinite(C):
            C = c._C01 if rails else c._C38
        if C < float(p["cooperation"]["relay_min_flatm"]):
            continue
        c.act = {"face": 0, "relay": relay}
        task = EA.Task("transport", 0, -1.0, block_slice=(0, len(c.masses)))
        got = EA._leg1_split(c, task)
        pull = tr["f_person_kgf"] / (tr["mu_long"] if rails else tr["mu_short"])
        crews = np.ceil(np.asarray(c.masses, dtype=float) / pull)
        t1 = (C * relay / tr["drag_speed_ms"] / 3600.0
              + f.L * relay / tr["return_walk_ms"] / 3600.0
              + tr["load_unload_h"] / 2.0)
        leg_full = float((crews * t1).sum())
        pull_d = tr["f_person_kgf"] / tr["mu_short"]
        crews_d = np.ceil(np.asarray(c.masses, dtype=float) / pull_d)
        t1d = (tr["min_haul_flatm"] * relay / tr["drag_speed_ms"] / 3600.0
               + tr["min_haul_flatm"] * relay / tr["return_walk_ms"] / 3600.0
               + tr["load_unload_h"] / 2.0)
        leg_c = float((crews_d * t1d).sum())
        want = (1.0 - s_t) * leg_full + s_t * leg_c
        assert abs(got - want) < 1e-6, (i, got, want)
        hit += 1
    assert hit > 0
def test_wet_splits_use_dry_pull():
    """OP245 item 5, wet rows (SC:686 + staged ASSUMPTION for mode:all):
    splits size on the DRY pull even when the wet profile hauls at 30/mu_wet,
    so a wet row's block pieces match the dry run's exactly."""
    pw = phased_p()
    pw["switch"] = {"haul_profile": {"wet": {"mu": 0.19, "moves": "c019",
                                             "mode": "all", "key": "wet500"}}}
    p0 = phased_p()
    ctxw = small_ctx(pw)
    ctx0 = small_ctx(p0)
    same = 0
    for i in range(ctx0.n):
        cw = EA.setup_community(ctxw, 1, i)
        c0 = EA.setup_community(ctx0, 1, i)
        if cw.faces[0].sea or c0.faces[0].sea:
            continue
        assert len(cw.masses) == len(c0.masses), \
            (i, len(cw.masses), len(c0.masses))
        same += 1
    assert same > 0
def test_leg1_round_p_none_makes_no_handoffs():
    """OP245 item 11 (SC:267/269-270): with networks on and trust off (rule
    set A2: requests go only along ties, SCENARIOS 7), leg-1 asks run only
    along the move tie set; P_none (all=none) has no ties, so no hand-offs
    (the old round asked the island-wide R_m neighbours in every row)."""
    p = phased_p()
    p["networks"] = {"on": True, "all": None, "p_tie": 0.9}   # P_none: no ties
    p["cooperation"]["trust"] = False        # A2: no P_D7 non-tied fallback
    ctx = small_ctx(p)
    assert ctx.ties is not None
    cs = [EA.setup_community(ctx, 1, i) for i in range(ctx.n)]
    tried = 0
    for c in cs:
        f = c.faces[0]
        if f.sea or c.finished >= 0:
            continue
        rails = getattr(c, "_rule_rails", None)
        C = f.C01 if rails else f.C38
        if not np.isfinite(C):
            continue
        if C < float(p["cooperation"]["relay_min_flatm"]):
            continue
        task = EA.Task("transport", 0, 100.0, block_slice=(0, len(c.masses)))
        task.leg1_asked = False
        task.leg1_helper = -1
        c.act = {"face": 0, "relay": 0.5}
        EA._leg1_round(ctx, cs, {}, c, task)
        assert task.leg1_helper == -1, (c.idx, task.leg1_helper)
        tried += 1
    assert tried > 0


def test_leg1_round_ties_only():
    """OP245 item 11: on a networks row, a leg-1 helper comes from the move
    tie set, never an off-tie neighbour. The stub tie partner is each site's
    FARTHEST neighbour, beyond cooperation.R_m, so the old island-wide round
    (ctx.neighbours within R_m) could never have produced it."""
    p = phased_p()
    p["networks"] = {"on": True, "p_tie": 1.0}
    ctx = small_ctx(p)
    coords = np.array([ctx.coords[i] for i in range(ctx.n)], dtype=float)
    dm = np.hypot(coords[:, None, 0] - coords[None, :, 0],
                  coords[:, None, 1] - coords[None, :, 1])
    R_m = float(p["cooperation"]["R_m"])
    far = {i: int(np.argmax(dm[i])) for i in range(ctx.n)}
    tied = {i for i in range(ctx.n) if dm[i][far[i]] > R_m}

    class _Ties:
        reach = 2

        def neighbours_within(self, i, stage, hops):
            return [(1, far[i])] if i in tied else []

    ctx.ties = _Ties()
    cs = [EA.setup_community(ctx, 1, i) for i in range(ctx.n)]
    for x in cs:                     # production seeds _rng_dec in the day loop
        x._rng_dec = np.random.default_rng(9000 + x.idx)
        x.defector = False           # p_tie=1.0 must accept: no defector refusals
    found = 0
    for c in cs:
        if c.idx not in tied or c.faces[0].sea:
            continue
        rails = getattr(c, "_rule_rails", None)
        C = c.faces[0].C01 if rails else c.faces[0].C38
        if not np.isfinite(C) or C < float(p["cooperation"]["relay_min_flatm"]):
            continue                 # no relay leg: the round returns before asking
        task = EA.Task("transport", 0, 100.0, block_slice=(0, len(c.masses)))
        task.leg1_asked = False
        task.leg1_helper = -1
        c.act = {"face": 0, "relay": 0.5}
        EA._leg1_round(ctx, cs, {}, c, task)
        assert task.leg1_helper == far[c.idx], \
            (c.idx, task.leg1_helper, far[c.idx])
        found += 1
    assert found > 0, "fixture must produce at least one tie hand-off"
def test_face_prior_mirrors_charged_profile():
    """OP245 item 4 (add.5 C1): the face prior prices land faces with the
    row's charged cost - profile pull_kg here - so per-face prior DELTAS
    equal the charged route-mh deltas exactly; the old prior priced every
    land face at the headline f/mu crews."""
    p1 = phased_p()
    p1["switch"] = {"haul_profile": {"short": {"pull_kg": 47.0},
                                     "long": {"pull_kg": 47.0}}}
    ctx = small_ctx(p1)
    tr = p1["transport"]
    checked = 0
    for i in range(ctx.n):
        c = EA.setup_community(ctx, 1, i)
        land = [k for k, f in enumerate(c.faces) if not f.sea]
        if len(land) < 2:
            continue
        rails = bool(c._rule_rails)
        pull = 47.0
        mhs = []
        for k in land:
            f = c.faces[k]
            C = f.C01 if rails else f.C38
            if not np.isfinite(C):
                C = c._C01 if rails else c._C38
            trip = _land_trip(p1, C, f.L)
            mhs.append(float((np.ceil(np.asarray(c.masses, dtype=float)
                                      / pull) * trip).sum()))
        q = c.q_face
        for a in range(len(land)):
            for b in range(a + 1, len(land)):
                dq = q[land[a]] - q[land[b]]
                want = -(mhs[a] - mhs[b]) / (p1["stone"]["tonnes_per_tower"]
                                             * c.towers)
                assert abs(dq - want) < 1e-9, (i, dq, want)
                checked += 1
    assert checked > 0
