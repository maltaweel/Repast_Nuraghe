"""Wave 2 (D044): requests, acceptance and trust on the tower-formula base, SCENARIOS.md 4.1 (A1 accept_fixed,
A2 trust, trust off), and the req_<stage> request dimensions."""
import math

from wave2_helpers import asks, build_tb_model

from model import mechanisms as mech
from model.community import ACTIVE


def _setup(fixture_cfg, **ov):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1, overrides=dict({"cooperation.imitation": False}, **ov))
    for i, a in m.agents.items():
        a.activate(0)
        m._active.add(i)
    snap = m.snapshot()
    m.world.snap = snap
    for a in m.agents.values():
        a.start_tower(snap)
    snap = m.snapshot()
    m.world.snap = snap
    return m, p, snap


def test_candidate_order_trust_distance_no_allies_first(fixture_cfg):
    m, p, snap = _setup(fixture_cfg)
    a = next(a for a in m.agents.values() if len(a.neighbours) >= 3)
    a.req = (1, 1, 1)
    j1, j2 = a.neighbours[0][0], a.neighbours[1][0]
    a.trust[j1], a.trust[j2] = 0.7, 0.9
    snap[j1] = snap[j1][:8] + ((a.idx,),) + snap[j1][9:]  # j1 trusts a: a-j1 allied (mutual >= 0.7)
    a.plan_requests(snap)
    order = [r[0] for r in asks(a, snap)]
    # 4.1 order: -trust, distance, index (no "allies first" on the tower base): j2 (0.9) before j1 (0.7, allied)
    assert order[0] == j2 and order[1] == j1
    rest = [(dk, j) for (j, dk, _th) in a.neighbours if j not in (j1, j2)]
    assert order[2] == min(rest)[1]


def test_request_dimension_gates_stage(fixture_cfg):
    m, p, snap = _setup(fixture_cfg)
    a = next(a for a in m.agents.values() if a.tasks and a.tasks[0].stage == "quarry" and a.neighbours)
    a.req = (0, 1, 1)
    a.plan_requests(snap)
    assert not any(st.stage == "quarry" for st in a.req_states)  # req_quarry = 0: the quarry task is not asked
    a.req = (1, 1, 1)
    a.plan_requests(snap)
    assert a.req_states[0].stage == "quarry"
    r = asks(a, snap, 0)
    assert r and all(x[1] == "quarry" and x[2] == 0 for x in r)


def test_backlog_open_tasks_only(fixture_cfg):
    m, p, snap = _setup(fixture_cfg)
    a = next(a for a in m.agents.values() if a.towers >= 2 and a.status == ACTIVE)
    exp = a.est_own_h(a.tasks) / (a.builders * 8)
    assert math.isclose(a.backlog_days(), exp)  # no estimate of the towers still to come


def test_accept_fixed_and_logit():
    from wave2_helpers import tb_params
    p = tb_params({"cooperation.accept_fixed": 0.5})
    assert mech.accept_prob(p, 0.1, 500.0, 9.0) == 0.5
    p = tb_params()
    z = 0.0 + 2.0 * 0.6 - 0.05 * 3.0 - 0.2 * 2.5
    assert math.isclose(mech.accept_prob(p, 0.6, 3.0, 2.5), 1 / (1 + math.exp(-z)))


def test_trust_moves_only_with_trust_on(fixture_cfg):
    for trust in (True, False):
        m, p, d, _ = build_tb_model(fixture_cfg, seed=3, overrides={"time.start_rate": 1.0, "cooperation.trust": trust})
        m.run()
        rows, edges, tr = m.gather_results()
        assert edges
        if trust:
            assert any(v != 0.5 for (_a, _b, v) in tr)
        else:
            assert all(v == 0.5 for (_a, _b, v) in tr)
