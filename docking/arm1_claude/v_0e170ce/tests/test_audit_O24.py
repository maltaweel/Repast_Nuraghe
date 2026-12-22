"""OP085 O24 (SCENARIOS.md 16.1: 'Leg MH = crews x trip(C, L, part, speed, load)'; walked blocks 'walking trip at
0.041667 m/s with load 0.25 h'): the walking trip is the trip rule at the walking speed on the flat-metre cost C (with
the minimum haul on whole trips), the walk back on L."""
import math

import numpy as np
from test_wave3_helpers import w3_model

from model import mechanisms as mech
from model import wave3 as mw3


def test_walking_trip_uses_C(fixture_cfg):
    wk = {"kg_per_person": 241.67, "min_crew": 3, "speed_ms": 0.041667, "load_h": 0.25, "min_kg": 0}
    m, p, d, _ = w3_model(fixture_cfg, {"switch.haul_profile": {"walk": wk}})
    a = next(x for i, x in sorted(m.agents.items()) if x.faces[0]["mode"] == "land" and x.builders >= 8)
    face = dict(a.faces[0], C=3000.0, L=1000.0)  # C much larger than L
    pieces = np.array([3000.0])
    mh = p["transport"]["min_haul_flatm"]
    wt = max(3000.0, mh) / 0.041667 / 3600 + max(1000.0, mh) / p["transport"]["return_walk_ms"] / 3600 + 0.25
    sl = math.ceil(3000.0 / mech.pull_for_mu(p, face["mu"])) * mech.trip_h_land(p, 3000.0, 1000.0)
    cw = max(3, math.ceil(3000.0 / 241.67))
    # spec addendum 4 L3 + addendum 8 A3 (8b M4): the per-piece min() compares the trips without the per-tonne
    # loading (trip_h_land has load_unload_h = 0 under L3), which is booked once for the tower's tonnes
    tonnes = float(pieces.sum()) / 1000
    rate = p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0
    assert math.isclose(mw3.land_haul(a, face, pieces, 0, tonnes)[1], min(sl, cw * wt) + tonnes * rate)
