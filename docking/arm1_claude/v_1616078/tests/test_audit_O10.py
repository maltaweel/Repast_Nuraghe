"""OP085 O10 (SCENARIOS.md 4.1 candidate order: skill, -trust, distance, index): no 'allies first' key."""
from audit_helpers import model, started

from model.community import ACTIVE


def test_ally_not_first(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.specialisation": False})
    a, _s = started(m, lambda x: len(x.neighbours) >= 3)
    j1, j2 = a.neighbours[0][0], a.neighbours[1][0]
    snap = {j: (ACTIVE, 50, 0.0, 0.0, 0.0, 0.0, -1.0, ("", -1, 0), (), False) for (j, _d, _t) in a.neighbours}
    a.trust[j1], a.trust[j2] = 0.7, 0.9
    snap[j1] = snap[j1][:8] + ((a.idx,),) + snap[j1][9:]  # a-j1 allied (mutual >= 0.7)
    order = [r[0] for r in a._candidates(snap, "quarry")]
    assert order[0] == j2 and order[1] == j1  # trust 0.9 before the ally at 0.7
