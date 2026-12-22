"""OP085 O25 (SCENARIOS.md 14.10 'One lintel per real tower, after the haul'): with the chain quarry -> dress ->
transport (O13) the lintel follows the haul and precedes the build."""
from test_wave3_helpers import w3_model

from model import wave3 as mw3

LI = {"kg": 3000, "max_asks": 10, "fallback_seasons": 5}


def test_lintel_after_the_haul(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.lintel": LI})
    a = next(iter(m.agents.values()))
    a.activate(0)
    tasks, _t = mw3.build_tasks(a, 0, 0, 0, True)
    st = [t.gate or t.stage for t in tasks]
    assert st == ["quarry", "dress", "transport", "lintel", "build"]
