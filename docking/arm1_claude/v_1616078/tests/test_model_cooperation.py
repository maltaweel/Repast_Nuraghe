"""Cooperation: logit acceptance (trust, backlog, distance), trust updates, alliances, join help with hands caps,
relay leg 1, helper walking, specialisation ordering, imitation, epsilon-greedy Q-learning, setup per fresh face,
defectors 0, requests off."""
import math

import numpy as np
import pandas as pd
import pytest

from model import mechanisms as mech
from model.community import ACTIVE, DONE, Chunk, HelperSlot, Task, run_tasks


def test_accept_logit(pd_):
    p, _ = pd_
    c = p["cooperation"]
    z = c["beta0"] + c["beta1"] * 0.6 - c["beta2"] * 12.0 - c["beta3"] * 4.0
    assert mech.accept_prob(p, 0.6, 12.0, 4.0) == pytest.approx(1 / (1 + math.exp(-z)))
    assert mech.accept_prob(p, 0.5, 100, 1) < mech.accept_prob(p, 0.5, 0, 1)
    assert mech.accept_prob(p, 0.5, 0, 9) < mech.accept_prob(p, 0.5, 0, 1)


def test_trust_updates_and_alliance(pd_):
    p, _ = pd_
    c = p["cooperation"]
    assert mech.trust_after(p, 0.5, True, False) == pytest.approx(0.5 + c["delta_up"])
    assert mech.trust_after(p, 0.5, False, True) == pytest.approx(0.5 - c["delta_down"])
    assert mech.trust_after(p, 0.5, False, False) == 0.5
    assert mech.trust_after(p, 0.95, True, False) == 1.0 and mech.trust_after(p, 0.1, False, True) == 0.0
    thr = c["alliance_threshold"]
    assert mech.is_alliance(p, thr, thr) and not mech.is_alliance(p, thr, thr - 0.01)


def test_eps_greedy_and_q(pd_):
    p, _ = pd_
    q = np.array([-3.0, -1.0, -2.0])
    assert mech.eps_greedy(q, 0.5, 0, 0.1) == 1
    assert mech.eps_greedy(q, 0.05, 2, 0.1) == 2
    assert mech.eps_greedy(np.array([-1.0, -1.0]), 0.5, 1, 0.1) == 0  # ties -> lowest index
    assert mech.q_update(p, -2.0, -4.0) == pytest.approx(-2.0 + p["cooperation"]["alpha"] * (-2.0))


def test_join_hands_and_cap(pd_):
    p, _ = pd_
    hpd = p["time"]["hours_per_day"]
    tk = Task("quarry", [Chunk("quarry", 800.0, disc=True, join=True, cap=12)], 1.0)
    slot = HelperSlot(1, 5, 1.0, 90.0, tk)
    used = run_tasks([tk], 10, hpd, 90.0, slot)
    assert used == pytest.approx(800.0 / (hpd * 12))  # helper capped to 12 - 10 = 2 hands
    assert slot.hours == pytest.approx(2 * hpd * used)
    tk = Task("dress", [Chunk("dress", 800.0, disc=True, join=True)], 0.5)
    slot = HelperSlot(1, 6, 1.0, 90.0, tk)
    used = run_tasks([tk], 10, hpd, 90.0, slot)  # owner factor 0.5, helper factor 1
    assert used == pytest.approx(800.0 / (hpd * (10 / 0.5 + 6 / 1.0)))
    assert slot.base == pytest.approx(6 * hpd * used)


def test_helper_days_limit(pd_):
    p, _ = pd_
    hpd = p["time"]["hours_per_day"]
    tk = Task("build", [Chunk("build", 1000.0, disc=True, join=True)], 1.0)
    slot = HelperSlot(1, 10, 1.0, 2.0, tk)
    used = run_tasks([tk], 10, hpd, 90.0, slot)
    assert slot.used == pytest.approx(2.0)
    assert used == pytest.approx(2.0 + (1000.0 - 2 * hpd * 20) / (hpd * 10))


def test_relay_leg1_by_helper(pd_):
    p, _ = pd_
    hpd = p["time"]["hours_per_day"]
    tk = Task("transport", [Chunk("transport", 400.0, join=True, relay=True, amt2=600.0)], 1.0)
    slot = HelperSlot(1, 5, 1.0, 90.0, tk)
    own, hel = [], []
    used = run_tasks([tk], 10, hpd, 90.0, slot, on_hours=lambda l, o, h: (own.append(o), hel.append(h)))
    t_o = 600 / (hpd * 10)  # owner finishes leg 2 first, then joins leg 1
    rest = 400 - hpd * 5 * t_o
    assert used == pytest.approx(t_o + rest / (hpd * 15))
    assert sum(hel) == pytest.approx(hpd * 5 * used) and sum(own) + sum(hel) == pytest.approx(1000.0)


def run_model(cfg, **ov):
    from conftest import build_model
    m = build_model(cfg, seed=4, overrides=ov)
    m.run()
    return m


def test_requests_off_means_no_help(fixture_cfg):
    m = run_model(fixture_cfg, **{"cooperation.requests": False})
    assert all(a.mh_helpers == 0 and not a.helped and a.n_relay_towers == 0 for a in m.agents.values())


def test_help_walk_setup_defectors(fixture_cfg):
    m = run_model(fixture_cfg)
    p = m.p
    assert not any(a.defector for a in m.agents.values())  # defector_frac 0
    assert sum(a.n_help_recv for a in m.agents.values()) > 0
    for a in m.agents.values():
        assert a.status == DONE
        assert a.mh["setup"] == pytest.approx(len(a.used_faces) * p["cooperation"]["setup_mh"])  # per fresh face
        nb = {j: th for j, _dk, th in a.neighbours}
        for (h, stage, kind), v in a.edges.items():
            assert h in nb  # helpers come from within R_m
            if kind == "walk":
                hands = v / (2 * nb[h])
                assert hands == pytest.approx(round(hands)) and hands >= 1
    given = sum(sum(a.mh_given.values()) for a in m.agents.values())
    recv = sum(a.mh_helpers for a in m.agents.values())
    assert given == pytest.approx(recv)


def test_trust_follows_help(fixture_cfg):
    m = run_model(fixture_cfg)
    c = m.p["cooperation"]
    for a in m.agents.values():
        for j, t in a.trust.items():
            assert 0.0 <= t <= 1.0
            helped_by_j = any(h == j for (h, _s, _k) in a.edges)
            if t > c["trust0"]:
                assert helped_by_j


def test_specialisation_ordering(fixture_cfg):
    """4.1 (OP085 O10, O16): candidates by skill MULTIPLIER (lower = more experienced), -trust, distance, index;
    an ally is not put first."""
    from conftest import build_model
    m = build_model(fixture_cfg)
    a = max(m.agents.values(), key=lambda x: len(x.neighbours))
    a.activate(0)
    a.start_tower({})
    a.req = (1, 1, 1)
    stage = a.tasks[0].stage
    si = {"quarry": 2, "dress": 3, "build": 4}[stage]
    snap = {}
    for k, (j, dk, th) in enumerate(a.neighbours):
        s = [ACTIVE, 50, 0.0, 0.0, 0.0, 0.0, -1.0, ("", -1, 0), (), False]
        s[si] = float(k)  # farther in the list = more skilled
        snap[j] = tuple(s)
    asked = [r[0] for r in a._candidates(snap, stage)]
    want = [j for j, _, _ in sorted(a.neighbours, key=lambda z: -snap[z[0]][si])]
    assert asked == want
    # an ally is NOT put first (O10): the order is unchanged
    ally = a.neighbours[0][0]
    a.trust[ally] = 0.9
    snap[ally] = snap[ally][:8] + ((a.idx,),) + snap[ally][9:]
    assert [r[0] for r in a._candidates(snap, stage)] == want


def test_imitation_copies_cheaper_neighbour(fixture_cfg):
    from conftest import build_model
    m = build_model(fixture_cfg, overrides={"cooperation.p_imit": 1.0, "cooperation.epsilon": 0.0})
    a = next(x for x in m.agents.values() if len(x.faces) >= 2 and x.neighbours and not x.near)
    a.activate(0)
    j = a.neighbours[0][0]
    tgt = a.faces[1]
    snap = {j: (DONE, 10, 0, 0, 0, 0.0, 0.5, (tgt["mode"], mech.face_key(tgt), (1, 1, 1), 0, 0), (), False)}
    a.last_cost_t = 1.0
    a.start_tower(snap)
    assert a.strategy[0] == 1 and a.n_imitations == 1
    b = next(x for x in m.agents.values() if x is not a and len(x.faces) >= 2 and x.neighbours and not x.near)
    b.activate(0)
    b.last_cost_t = 0.1  # neighbour is not cheaper: no copy
    snap = {b.neighbours[0][0]: snap[j]}
    b.start_tower(snap)
    assert b.n_imitations == 0 and b.strategy[0] == int(np.argmax(b.q_face))


def test_accepting_reserves_no_days(fixture_cfg):
    """Addendum 2026-11-07j (replaces test_helping_reduces_own_days, C07): accepting a request sets aside none of the
    helper's days; the accepted part is a task of the helper in its one daily pool (tests/test_addj_helper_time.py)."""
    from conftest import build_model
    from model import helptime as mht
    m = build_model(fixture_cfg)
    a, o = (m.agents[i] for i in sorted(m.agents)[:2])
    o.builders = 4
    tk = Task("quarry", [Chunk("quarry", 800.0, disc=True, join=True)], 1.0)
    pt = mht.make_join_part(o, a, tk, 4, 1.0, 3.0, mht.REQ, 1)
    assert pt in a.held and a.own_days() == m.p["time"]["season_days"] == a.free_days()
