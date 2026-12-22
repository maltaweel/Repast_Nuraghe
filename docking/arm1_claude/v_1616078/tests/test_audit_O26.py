"""OP085 O26 (SCENARIOS.md 14.10: 'the build waits. It asks again each season. After fallback_seasons the own party
moves it'): the lintel is asked in the season it is reached (season plan at the season start), not only once it is
the head task at a later season start; after fallback_seasons failed seasons the owner moves it."""
import math

from test_wave3_helpers import w3_model

from model import mechanisms as mech
from model import wave3 as mw3

LI = {"kg": 3000, "max_asks": 10, "fallback_seasons": 2}


def _owner(cfg, accept):
    m, p, d, _ = w3_model(cfg, {"switch.lintel": LI, "cooperation.accept_fixed": accept}, seed=1)
    a = next(a for i, a in sorted(m.agents.items())
             if a.faces[0]["mode"] == "land" and len(a.neighbours) >= 4
             and math.ceil(3000 / mech.pull_for_mu(p, a.faces[0]["mu"])) > a.builders)
    a.activate(0)
    m._active.add(a.idx)
    for (j, _dk, _th) in a.neighbours:
        m.agents[j].activate(0)
    snap = m.snapshot()
    m.world.snap = snap
    tasks, _t = mw3.build_tasks(a, 0, 0, 0, False)
    tr = next(t for t in tasks if t.stage == "transport")
    lt = next(t for t in tasks if t.gate == "lintel")
    for ch in tr.chunks:  # a short haul ahead of the lintel: the lintel is reached in this season
        ch.amt = min(ch.amt, 1.0)
    a.tasks = [tr, lt] + [t for t in tasks if t.stage == "build"]
    return m, a, lt, snap


def test_asked_when_reached_this_season(fixture_cfg):
    m, a, lt, snap = _owner(fixture_cfg, 1.0)
    assert a.tasks[0] is not lt
    mw3.lintel_asks(m, [a.idx], snap)
    assert not lt.blocked  # asked at this season start although the haul is still the head task


def test_fallback_after_fallback_seasons(fixture_cfg):
    m, a, lt, snap = _owner(fixture_cfg, 0.0)
    for k in range(LI["fallback_seasons"]):
        mw3.lintel_asks(m, [a.idx], snap)
        assert lt.blocked and a.w3.lintel_waits == k + 1
    mw3.lintel_asks(m, [a.idx], snap)  # 2 failed seasons -> the own party moves it
    assert not lt.blocked
