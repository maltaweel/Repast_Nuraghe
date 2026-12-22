"""Spec addendum 8 A3: walked blocks (16.1 haul_profile.walk) under ADD-4 L3. The per-tonne loading is booked once
for the tower's tonnes (tonnes x load_ph_per_t, half on a relay leg) whether pieces are walked or sledged; the
per-piece min(sledge crew x sledge trip, cw x walking trip) compares the trips without it (walk.load_h stays in the
walking trip). Without walk, and with walk but no walkable piece, the leg MH is the previous rule."""
import math

import numpy as np

from test_wave3_helpers import w3_model

from model import mechanisms as mech
from model import wave3 as mw3

WK = {"kg_per_person": 241.67, "min_crew": 3, "speed_ms": 0.041667, "load_h": 0.25, "min_kg": 1000}
PIECES = np.array([1200.0, 1800.0, 2400.0])  # every piece walkable (>= min_kg, crew <= builders)
TONNES = float(PIECES.sum()) / 1000.0


def _agent(cfg, hp):
    m, p, d, _ = w3_model(cfg, {"switch.haul_profile": hp})
    a = next(a for i, a in sorted(m.agents.items())
             if a.faces[0]["mode"] == "land" and a.builders >= 10 and a.faces[0]["C"] < 400)
    return a, p, d


def _walk_trip(p, C, L, whole):
    tr = p["transport"]
    if whole:
        mh = float(tr["min_haul_flatm"])
        C, L = max(C, mh), max(L, mh)
        return C / WK["speed_ms"] / 3600 + L / tr["return_walk_ms"] / 3600 + WK["load_h"]
    return C / WK["speed_ms"] / 3600 + L / tr["return_walk_ms"] / 3600 + WK["load_h"] / 2


def _want(p, face, pieces, C, L, whole, ok):
    """Per piece min(sledge, walk) without the per-tonne term, + the tower's tonnes x 1.2 (x 0.5 on a leg)."""
    pull = mech.pull_for_mu(p, face["mu"])
    wt = _walk_trip(p, C, L, whole)
    trip = mw3._seg(p, 1.0, C, L, whole, p["transport"]["drag_speed_ms"], None, 0.0)
    tot = 0.0
    for m in pieces:
        sl = math.ceil(m / pull) * trip
        cw = max(WK["min_crew"], math.ceil(m / WK["kg_per_person"]))
        tot += min(sl, cw * wt) if ok(m, cw) else sl
    return tot + TONNES * 1.2 * (1.0 if whole else 0.5)


def test_whole_trip_books_loading_once(fixture_cfg):
    a, p, d = _agent(fixture_cfg, {"walk": WK})
    assert mech.load_rate(p) == 1.2 and mech.load_unload_h(p) == 0.0
    face = a.faces[0]
    ok = lambda m, cw: m >= 1000 and cw <= a.builders  # noqa: E731
    assert all(ok(m, max(3, math.ceil(m / 241.67))) for m in PIECES)
    got = mw3.land_haul(a, face, PIECES, 0, TONNES)[1]
    assert math.isclose(got, _want(p, face, PIECES, face["C"], face["L"], True, ok), rel_tol=1e-12)
    # the loading part is exactly tonnes x 1.2 whatever the trips: with walking trips cheaper for every piece
    wt = _walk_trip(p, face["C"], face["L"], True)
    cws = [max(3, math.ceil(m / 241.67)) for m in PIECES]
    pull = mech.pull_for_mu(p, face["mu"])
    trip = mw3._seg(p, 1.0, face["C"], face["L"], True, p["transport"]["drag_speed_ms"], None, 0.0)
    if all(cw * wt <= math.ceil(m / pull) * trip for m, cw in zip(PIECES, cws)):
        assert math.isclose(got - sum(cw * wt for cw in cws), TONNES * 1.2, rel_tol=1e-9)


def test_relay_leg_books_half(fixture_cfg):
    a, p, d = _agent(fixture_cfg, {"walk": WK})
    face = a.faces[0]
    ok = lambda m, cw: m >= 1000 and cw <= a.builders  # noqa: E731
    fr = p["cooperation"]["relay_fractions"][1]
    c1, l1, c2, l2 = face["legs"][fr]
    g1, g2 = mw3.land_haul(a, face, PIECES, 2, TONNES)
    assert math.isclose(g1, _want(p, face, PIECES, c1, l1, False, ok), rel_tol=1e-12)
    assert math.isclose(g2, _want(p, face, PIECES, c2, l2, False, ok), rel_tol=1e-12)


def _no_walk_rule(p, face, pieces, C, L, whole, tonnes):
    """The previous (and unchanged) sledge rule of a land_haul segment without walk: crews x trip + tonnes x 1.2."""
    pull = mech.pull_for_mu(p, face["mu"])
    cs = float(np.sum(np.ceil(pieces / pull)))
    return mw3._seg(p, cs, C, L, whole, p["transport"]["drag_speed_ms"], None, tonnes)


def test_walk_off_unchanged(fixture_cfg):
    a, p, d = _agent(fixture_cfg, {"short": {"speed_ms": p_speed()}, "long": {"speed_ms": p_speed()}})
    face = a.faces[0]
    got = mw3.land_haul(a, face, PIECES, 0, TONNES)[1]
    assert got == _no_walk_rule(p, face, PIECES, face["C"], face["L"], True, TONNES)


def test_walk_on_but_no_walkable_piece_unchanged(fixture_cfg):
    a, p, d = _agent(fixture_cfg, {"walk": WK})
    face = a.faces[0]
    small = np.array([300.0, 500.0, 900.0])  # all below min_kg
    t = float(small.sum()) / 1000.0
    got = mw3.land_haul(a, face, small, 0, t)[1]
    assert got == _no_walk_rule(p, face, small, face["C"], face["L"], True, t)


def p_speed():
    from test_wave3_helpers import w3_params
    return float(w3_params()["transport"]["drag_speed_ms"])
