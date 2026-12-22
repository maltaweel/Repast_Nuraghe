"""OP085 O5 (SCENARIOS.md 4.1: backlog_days(j) = sum over j's OPEN tasks of (total - done) / (B_j hours_per_day)):
the headline backlog has no estimate of the towers still to come."""
import math

from audit_helpers import model, started


def test_backlog_open_tasks_only(fixture_cfg):
    m = model(fixture_cfg)
    a, _s = started(m, lambda x: x.towers >= 3)
    assert math.isclose(a.backlog_days(), a.est_own_h(a.tasks) / (a.builders * a.p["time"]["hours_per_day"]))
    b = next(x for x in m.agents.values() if x.status == 0)
    b.activate(0)  # activated, no tower planned yet: no open task
    assert b.backlog_days() == 0.0
