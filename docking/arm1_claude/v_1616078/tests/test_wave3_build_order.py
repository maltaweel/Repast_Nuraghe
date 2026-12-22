"""Wave 3 (D049): build order, SCENARIOS.md section 10 (staged complexes, protonuraghi first with type cost, peer
emulation), streams default_rng([seed, 4242]), [seed, 4242, 10], [seed, 4242, 11], [seed, 4242, 20]."""
import math

import numpy as np

from test_wave3_helpers import activate, chunks, run, w3_model, w3_params

from model import mechanisms as mech
from model import wave3 as mw3

PROTO = "Nuraghe a corridoio (protonuraghe)"


def test_staged_units_and_slices():
    p = w3_params({"switch.phase_order": {"rule": "staged", "staged_share": 0.7}})
    towers = np.array([1, 2, 3, 1, 5, 2, 1, 4, 1, 2, 7, 1, 3, 1, 1, 2, 1, 1, 6, 1])
    n, seed = len(towers), 4
    coh, staged = mw3.order_units(seed, p, towers, ["x"] * n)
    base = np.random.default_rng([seed, 4242]).permutation(n)
    u = np.random.default_rng([seed, 4242, 10]).random(n)
    assert np.array_equal(staged, (towers >= 2) & (u < 0.7))
    add = [int(i) for i in np.random.default_rng([seed, 4242, 11]).permutation(n) if staged[i]]
    units = [(int(i), 1 if staged[i] else None) for i in base] + [(i, None) for i in add]
    m = len(units)
    for j in range(10):
        sl = units[(j * m) // 10:((j + 1) * m) // 10]
        ids = list(dict.fromkeys(i for i, _ in sl))
        want = [(i, None if sum(1 for k, _ in sl if k == i) > 1 else dict(sl)[i]) for i in ids]
        assert coh[j] == want
    # s = 0: the headline cohorts
    p0 = w3_params({"switch.phase_order": {"rule": "staged", "staged_share": 0.0}})
    coh0, _ = mw3.order_units(seed, p0, towers, ["x"] * n)
    k = mech.cohorts(seed, p0, n)
    assert [sorted(i for i, _ in c) for c in coh0] == [sorted(np.flatnonzero(k == j)) for j in range(10)]


def test_staged_sites_pause_after_the_keep_and_resume_with_the_addition_crew(fixture_cfg):
    ov = {"switch.phase_order": {"rule": "staged", "staged_share": 1.0, "addition_crew_factor": 0.5}}
    m, p, d, sites = w3_model(fixture_cfg, ov, seed=2)
    b0 = {i: a.builders for i, a in m.agents.items()}
    keep_coh = {}
    add_coh = {}
    for k, lst in enumerate(m.units):
        for i, hi in lst:
            (keep_coh if hi == 1 else add_coh)[i] = k
    split = [i for i in keep_coh if i in add_coh]
    assert split, "fixture should have staged sites whose keep and additions are in different cohorts"
    rows = {r["idx"]: r for r in run(m)[0]}
    assert m.finished
    for i in split:
        a = m.agents[i]
        assert a.tower == a.towers and rows[i]["cohort"] == keep_coh[i]
        assert a.builders == max(1, math.floor(0.5 * b0[i] + 0.5))
        assert m.cohort_start[add_coh[i]] > rows[i]["start_season"]
    for i, a in m.agents.items():  # unstaged sites keep their party; OP085 O30: merged staged sites build their
        if i not in split:              # additions with the addition crew too
            if m.staged[i] and a.towers >= 2:
                assert a.builders == max(1, math.floor(0.5 * b0[i] + 0.5))
            else:
                assert a.builders == b0[i]


def test_types_first_puts_the_type_in_the_first_cohorts():
    p = w3_params({"switch.phase_order": {"rule": "types_first", "types": [PROTO]}})
    types = [PROTO if i % 4 == 0 else "Nuraghe (generico)" for i in range(40)]
    coh, _ = mw3.order_units(7, p, np.ones(40, int), types)
    base = np.random.default_rng([7, 4242]).permutation(40)
    flat = [i for c in coh for i, _ in c]
    assert flat == [int(i) for i in base if types[i] == PROTO] + [int(i) for i in base if types[i] != PROTO]
    assert all(types[i] == PROTO for i, _ in coh[0] + coh[1])


def test_emulation_draws_weighted_by_built_towers_within_R():
    p = w3_params({"switch.phase_order": {"rule": "emulation", "strength": 1.0, "R_m": 5000}})
    rng = np.random.default_rng(0)
    xy = rng.uniform(0, 20000, (60, 2))
    towers = rng.choice([1, 1, 2, 3, 5], 60)
    coh = mw3.emulation_cohorts(9, p, xy, towers)
    base = np.random.default_rng([9, 4242]).permutation(60)
    assert [i for i, _ in coh[0]] == [int(i) for i in base[:6]]
    # replay: cohort 2 from the stream [seed, 4242, 20] with w = 1 + k T
    built = np.zeros(60, bool)
    built[base[:6]] = True
    r = np.random.default_rng([9, 4242, 20])
    dd = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
    near = (dd <= 5000) & ~np.eye(60, dtype=bool)
    for j in range(1, 10):
        T = (near * (towers * built)[None, :]).sum(axis=1)
        unb = np.flatnonzero(~built)
        w = 1.0 + T[unb]
        pick = r.choice(unb, 6, replace=False, p=w / w.sum())
        assert [i for i, _ in coh[j]] == [int(i) for i in pick]
        built[pick] = True


def test_type_cost_scales_blocks_stages_and_lift(fixture_cfg):
    v, h = 2.084, 0.5
    ov = {"switch.type_cost": {PROTO: {"volume": v, "height": h}}}
    m, p, d, _ = w3_model(fixture_cfg, ov, seed=1)
    a, _snap = activate(m, lambda a: a.site_type == PROTO and a.faces[0]["mode"] == "land")
    assert a.w3.vf == v and a.w3.hf == h and a.vf_blocks == v
    masses, tw = a._blocks()
    tgt = p["stone"]["tonnes_per_tower"] * 1000.0 * a.mf_site * v * a.towers
    assert masses.sum() >= tgt and masses[:-1].sum() < tgt
    ch = chunks(mw3.build_tasks(a, 0, 0, 0, True)[0])
    face = a.faces[0]
    assert math.isclose(ch[("quarry", "quarry")], mech.quarry_base_ph(p, d, face["on_outcrop"], face["cls"]) * v)
    assert math.isclose(ch[("build", "build")], mech.build_base_ph(d) * v)
    pieces, _c = mw3.tower_pieces(a, face, a.tower_masses(0, face))
    assert math.isclose(ch[("build", "lift")], len(pieces) * d["lift_ph_per_piece_lever"] * h)
