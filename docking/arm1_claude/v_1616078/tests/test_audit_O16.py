"""OP085 O16 (SCENARIOS.md 4.1 item 1: 'skill multiplier of the candidate in that stage ... lower = more
experienced'): at b = 1 every multiplier is 1, so the order falls through to -trust, distance, index."""
from audit_helpers import model, started

from model.community import ACTIVE


def test_order_by_multiplier(fixture_cfg):
    for b in (1.0, 0.85):
        m = model(fixture_cfg, overrides={"cooperation.b": b})
        from model import derived
        m.d = derived.compute(m.p)
        a, _s = started(m, lambda x: len(x.neighbours) >= 3)
        a.d = m.d
        snap = {}
        for k, (j, _dk, _th) in enumerate(a.neighbours):
            snap[j] = (ACTIVE, 50, float(k), 0.0, 0.0, 0.0, -1.0, ("", -1, 0), (), False)  # quarry skill = k
        j_low = a.neighbours[0][0]
        a.trust[j_low] = 0.9  # the least skilled candidate is the most trusted
        order = [r[0] for r in a._candidates(snap, "quarry")]
        if b == 1.0:
            assert order[0] == j_low  # equal multipliers: trust decides
        else:
            assert order[0] == a.neighbours[-1][0]  # most experienced first
