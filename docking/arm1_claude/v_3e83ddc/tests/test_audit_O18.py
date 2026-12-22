"""OP085 O18 (SCENARIOS.md 4.1: imitation of the cheapest-per-tonne neighbour 'whose cost is below one's own'; the
cost is the reward's own MH per tonne): last_cost_t = own MH / tonnes, not own + helpers."""
import math

from audit_helpers import model, started


def test_imitation_cost_is_own_mh(fixture_cfg):
    m = model(fixture_cfg)
    a, snap = started(m, lambda x: x.towers >= 2)
    a.tower_own_h, a.tower_all_h = 1000.0, 5000.0
    a.finish_tower(0, snap, defer_start=True)
    assert math.isclose(a.last_cost_t, 1000.0 / a.tower_tonnes)
