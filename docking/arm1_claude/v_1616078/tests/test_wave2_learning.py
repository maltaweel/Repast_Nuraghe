"""Wave 2 (D044): strategy learning on the tower-formula base, SCENARIOS.md 4.1 (dimensions, epsilon-greedy with a
random tie-break, priors, reward -own MH / tonnes, imitation by outcrop region) and 4.4 (fixed_quarry_face=0:
always the cheapest face, no draws for that dimension)."""
import math

import numpy as np

from wave2_helpers import build_tb_model

from model import mechanisms as mech


def test_eps_greedy_random_tie_break():
    q = np.array([-3.0, -1.0, -1.0, -5.0])
    assert mech.eps_greedy_tb(q, 0.5, 0.0, 0.1) == 1 and mech.eps_greedy_tb(q, 0.5, 0.99, 0.1) == 2
    assert mech.eps_greedy_tb(q, 0.05, 0.99, 0.1) == 3 and mech.eps_greedy_tb(q, 0.05, 0.0, 0.1) == 0


def _first_tower(m, a):
    a.activate(0)
    m._active.add(a.idx)
    snap = m.snapshot()
    m.world.snap = snap
    a.start_tower(snap)
    return snap


def test_draws_and_dimensions(fixture_cfg):
    for tracks, ff in ((False, None), (True, None), (False, 0)):
        ov = {"cooperation.imitation": False, "cooperation.tracks": tracks}
        if ff is not None:
            ov["cooperation.fixed_quarry_face"] = ff
        m, p, d, _ = build_tb_model(fixture_cfg, seed=5, overrides=ov)
        a = next(a for a in m.agents.values() if len(a.faces) >= 3 and a.faces[0]["C03"] > 300)
        _first_tower(m, a)
        dims = ["face", "req_quarry", "req_dress", "req_build", "relay"] + (["track"] if tracks else [])
        assert a.dims == dims
        rng = np.random.default_rng([5, a.uidn, 7])
        rng.random()  # u_imit
        for k in dims:
            if k == "face" and ff is not None:
                continue
            ue, up = rng.random(), rng.random()
            exp = mech.eps_greedy_tb(a.qd[k], ue, up, 0.1)
            if k == "relay" and not mech.relay_eligible(p, a.faces[a.choice["face"]]):
                exp = 0
            assert a.choice[k] == exp, k
        # the decision stream has advanced exactly by these draws
        assert a.rng.random() == rng.random()
        if ff is not None:
            assert a.choice["face"] == 0 and a.strategy[0] == 0


def test_priors_and_reward_per_tonne(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=6, overrides={"cooperation.imitation": False})
    a = next(a for a in m.agents.values() if len(a.faces) >= 2 and not a.near)
    a.activate(0)
    for i in range(len(a.faces)):
        tasks, tonnes = a.build_tasks_tb(0, i, 0, 0, True)
        assert math.isclose(a.qd["face"][i], -a.est_own_h(tasks) / tonnes)
    for k in ("req_quarry", "req_dress", "req_build", "relay"):
        assert np.all(a.qd[k] == 0.0)  # OP085 O22: SCENARIOS.md 4.1 gives a prior for the face only
    m._active.add(a.idx)
    snap = m.snapshot()
    m.world.snap = snap
    a.start_tower(snap)
    fi = a.strategy[0]
    q0 = a.qd["face"][fi]
    a.tower_own_h, a.tower_all_h = 12345.0, 13000.0
    a.finish_tower(0, snap, defer_start=True)
    r = -12345.0 / a.tower_tonnes
    assert math.isclose(a.qd["face"][fi], q0 + 0.5 * (r - q0))


def test_imitation_copies_region_and_dims(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=7, overrides={"cooperation.p_imit": 1.0})
    a = next(a for a in m.agents.values() if a.neighbours and len(a.faces) >= 2 and not a.near)
    j = a.neighbours[0][0]
    a.activate(0)
    m._active.add(a.idx)
    snap = m.snapshot()
    target = a.faces[1]
    snap[j] = snap[j][:6] + (5.0, ("land", ("region", target["face_id"]), (0, 1, 0), 3, 0)) + snap[j][8:]
    m.world.snap = snap
    a.start_tower(snap)
    assert a.faces[a.strategy[0]]["face_id"] == target["face_id"] and a.req == (0, 1, 0)
    assert a.n_imitations == 1
