"""ADD-4 S4 (spec text): every literal 100 m minimum in PARAMETERS.md / SCENARIOS.md reads transport.min_haul_flatm
(15 under ADD-2). Engine A places: PM:140-141 sea trip land legs (mechanisms.trip_h_sea_parts), PM:113 / SC:125 whole
route of the headline and of the tower base (mechanisms.trip_h_land, towerbase.transport_mh), PM:159-160 relay
minimum (relay_min_flatm is its own key, no 100 m floor in code), SC:565 rubble carry (wave3 fillcarry), SC:602
bichrome Lc, SC:614 cart whole trips (wave3.cart_mh floor_m); SC:855 / 872 are engine B (day-based). Each follows
transport.min_haul_flatm, checked here at an arbitrary value."""
import inspect
import re
from pathlib import Path

import numpy as np
import pytest
from audit_helpers import params

from model import mechanisms as mech
from model import towerbase as mtb
from model import wave3 as mw3

MH = 37.0


def _p():
    return params({"transport.min_haul_flatm": MH})


def test_no_literal_100_floor_in_model():
    src = "\n".join(f.read_text() for f in (Path(__file__).resolve().parents[1] / "model").glob("*.py"))
    assert not re.search(r"max\([^()\n]*\b100(\.0)?\b", src)


def test_trip_and_sea_legs_and_tower_base(pd_):
    _p0, d = pd_
    p = _p()
    tr = p["transport"]
    # spec addendum 4 L3 (add4.load_per_tonne ON, D065): load_unload_h per crew member counts as 0; the loading is
    # load_ph_per_t x tonnes per trip instead (scenarios/spec_addendum.yaml)
    lu = 0.0 if p["add4"]["load_per_tonne"] else tr["load_unload_h"]
    rate = p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0
    assert mech.trip_h_land(p, 0, 0) == pytest.approx(MH / tr["drag_speed_ms"] / 3600 + MH / tr["return_walk_ms"] / 3600
                                                      + lu)
    land, _b = mech.trip_h_sea_parts(p, d, 0, 0, 0, 0, 1.0)
    assert land == pytest.approx(2 * MH / tr["drag_speed_ms"] / 3600 + 2 * MH / tr["return_walk_ms"] / 3600
                                 + 2 * p["sea"]["transfer_h"])
    m = np.array([450.0, 900.0])
    crew = np.ceil(m / tr["pull_kg_per_person"]).sum()
    face = {"mode": "land", "C": 0.0, "L": 0.0, "route": None, "legs": {}}
    assert mtb.transport_mh(p, d, face, m, 10, 0)[1] == pytest.approx(crew * mech.trip_h_land(p, 0, 0)
                                                                     + rate * m.sum() / 1000)  # L3: + per tonne


def test_switch_floors_read_the_parameter():
    c = {"payload_t": 5, "men_per_wagon": 6, "loaded_ms": 0.46389, "empty_ms": 0.69444, "load_ph_per_t": 1.2}
    assert mw3.cart_mh(c, 5.0, 0.0, True, MH) == pytest.approx(6 * (MH / 0.46389 + MH / 0.69444) / 3600 + 5 * 1.2)
    for fn, pat in ((mw3.land_haul, r"cart_mh\(carts, tonnes, face\[\"L\"\], True, p\[\"transport\"\]\[\"min_haul_flatm\"\]\)"),
                    (mw3.bichrome_mh, r"max\(float\(p\[\"transport\"\]\[\"min_haul_flatm\"\]\)"),
                    (mw3.build_tasks, r"max\(Lc, float\(p\[\"transport\"\]\[\"min_haul_flatm\"\]\)\)")):
        assert re.search(pat, inspect.getsource(fn)), fn.__name__
