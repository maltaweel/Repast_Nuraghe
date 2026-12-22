"""OP085 O9 (SCENARIOS.md 4.1: reward -(own MH of the tower)/tonnes; first-tower prior -(whole-route MH + stage MH +
setup)/tonnes): the headline Q values are per tonne (not per 1000 MH)."""
import math

from audit_helpers import model


def test_prior_and_reward_per_tonne(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.imitation": False})
    a = next(x for x in m.agents.values() if not x.near and len(x.faces) >= 2)
    a.activate(0)
    for i in range(len(a.faces)):
        tasks, tonnes = a.build_tasks(0, i, 0, True)
        assert math.isclose(a.qd["face"][i], -a.est_own_h(tasks) / tonnes)
    m._active.add(a.idx)
    snap = m.snapshot()
    m.world.snap = snap
    a.start_tower(snap)
    fi = a.strategy[0]
    q0 = a.qd["face"][fi]
    a.tower_own_h = 5000.0
    a.finish_tower(0, snap, defer_start=True)
    assert math.isclose(a.qd["face"][fi], q0 + a.p["cooperation"]["alpha"] * (-5000.0 / a.tower_tonnes - q0))
