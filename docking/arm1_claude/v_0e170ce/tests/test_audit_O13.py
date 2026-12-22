"""OP085 O13 (SCENARIOS.md 3 'These runs use the headline engine (... task chain quarry -> dress -> [track] ->
transport or relay -> build ...)'): the headline chain is quarry -> dress -> transport -> build."""
from audit_helpers import model


def test_headline_chain(fixture_cfg):
    m = model(fixture_cfg)
    a = next(x for x in m.agents.values() if x.towers >= 2)
    a.activate(0)
    tasks, _t = a.build_tasks(0, 0, 0)
    assert [t.stage for t in tasks] == ["quarry", "dress", "transport", "build"]
