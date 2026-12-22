"""Wave 3 (D049): lintels, SCENARIOS.md 14.10: crew = ceil(kg / pull of the site's route rule), MH = crew x the
whole-route trip on face 0; crew <= B: the owner moves it; otherwise neighbours within R_m (trust, then distance) are
asked in turn up to max_asks, each acceptance adds the helper's whole party until the hands suffice; labour split in
proportion to hands, helpers walk to the face-0 quarry, all charged to the owner (mh_lintel); after fallback_seasons
the own party moves it at the same labour."""
import math

import pytest

from test_wave3_helpers import run, w3_model

from model import mechanisms as mech
from model import wave3 as mw3

LI = {"kg": 3000, "max_asks": 10, "fallback_seasons": 2}


def _setup(cfg, accept):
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
    lt = next(t for t in tasks if t.gate == "lintel")
    a.tasks = [lt] + [t for t in tasks if t.stage == "build"]
    return m, p, a, lt, snap


def test_lintel_needs_hands_and_splits_labour(fixture_cfg):
    m, p, a, lt, snap = _setup(fixture_cfg, 1.0)
    f0 = a.faces[0]
    crew = math.ceil(3000 / mech.pull_for_mu(p, f0["mu"]))
    # S20 lintel haul + spec addendum 4 L3 (load_per_tonne ON, D065): + load_ph_per_t x the lintel's 3 t
    assert f0["mode"] == "land"
    mh = crew * mech.trip_h_land(p, f0["C"], f0["L"]) \
        + (p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0) * 3000 / 1000
    assert lt.lintel == (crew, mh) and lt.blocked and lt.chunks[0].amt == mh
    assert a.head_stage() is None  # no ordinary request on a lintel
    order = sorted((-0.5, dk, j) for (j, dk, _th) in a.neighbours)
    mw3.lintel_asks(m, [a.idx], snap)
    assert not lt.blocked
    hands, used = a.builders, []
    for _t, _dk, j in order:
        used.append(j)
        hands += m.agents[j].builders
        if hands >= crew:
            break
    assert hands >= crew
    assert math.isclose(lt.chunks[0].amt, mh * a.builders / hands)
    # addendum 2026-11-07j: each helper's share and walk are a help part, a task on its own pool (no days booked);
    # mh_lintel and the edges are booked as the part is worked (tests/test_addj_helper_time.py)
    assert [pt.idx for pt in lt.parts] == used
    for pt in lt.parts:
        b = m.agents[pt.idx]
        share = mh * b.builders / hands
        walk = b.builders * math.hypot(m.world.x[pt.idx] - f0["qx"], m.world.y[pt.idx] - f0["qy"]) / 1.39 / 3600
        assert pt in b.held and pt.hands == b.builders
        assert [(c.walk, c.amt) for c in pt.chunks] == [(True, pytest.approx(walk)), (False, pytest.approx(share))]
    assert a.mh["lintel"] == 0.0 and not a.edges


def test_fallback_after_failed_seasons(fixture_cfg):
    m, p, a, lt, snap = _setup(fixture_cfg, 0.0)
    for k in range(2):
        mw3.lintel_asks(m, [a.idx], snap)
        assert lt.blocked and a.w3.lintel_waits == k + 1
    mw3.lintel_asks(m, [a.idx], snap)
    assert not lt.blocked and lt.chunks[0].amt == lt.lintel[1]


def test_lintel_runs_end_to_end(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.lintel": LI}, seed=2)
    rows = run(m)[0]
    assert m.finished and "lintel" in m.labels and sum(r["mh_lintel"] for r in rows) > 0
    for r in rows:
        assert math.isclose(r["mh_total"], sum(r[f"mh_{x}"] for x in m.labels))
