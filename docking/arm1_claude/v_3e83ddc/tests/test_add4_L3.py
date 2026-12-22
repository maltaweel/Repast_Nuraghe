"""ADD-4 L3 (flag add4.load_per_tonne, default off): loading per tonne, independent of the drag crew. Flag off: the
trip formula with load_unload_h per crew member (PARAMETERS.md 113), exactly. Flag on: load + unload =
load_ph_per_t (1.2) x tonnes moved (half on each relay leg), the per-crew load_unload_h counts as 0; a row that sets
transport.load_unload_h keeps it."""
import math

import numpy as np
import pytest
from audit_helpers import model, params

from model import mechanisms as mech
from model import params as mp
from model import towerbase as mtb

ON = {"add4.load_per_tonne": True}
OFF = {"add4.load_per_tonne": False}  # D065: L3 is ON by default for per-site tech-rule rows; the old rule = flag off


def _face(p, L=2000.0, C=2200.0):
    fr = p["cooperation"]["relay_fractions"]
    return {"mode": "land", "C": C, "L": L, "C03": C, "mu": mech.land_mu(p, L),
            "legs": {f: (f * C, f * L, (1 - f) * C, (1 - f) * L) for f in fr}}


PIECES = np.array([450.0, 1200.0, 90.0, 2000.0])


def test_flag_off_is_per_crew(pd_):
    from model import derived
    p = params(OFF)  # D065: explicit OFF (the default is ON since D065)
    d = derived.compute(p)
    tr = p["transport"]
    assert p["add4"]["load_per_tonne"] is False and mech.load_unload_h(p) == tr["load_unload_h"] > 0
    face = _face(p)
    crew = float(np.sum(mech.crews(PIECES, mech.pull_for_mu(p, face["mu"]))))
    trip = (max(face["C"], tr["min_haul_flatm"]) / tr["drag_speed_ms"] + face["L"] / tr["return_walk_ms"]) / 3600 \
        + tr["load_unload_h"]
    assert mech.transport_mh(p, d, face, PIECES, 0)[1] == pytest.approx(crew * trip, rel=1e-14)
    assert mech.load_mh(p, PIECES) == 0.0


def test_flag_on_per_tonne(pd_):
    _p, d = pd_
    p = params(ON)
    tr = p["transport"]
    rate = p["add4"]["load_ph_per_t"]
    t = PIECES.sum() / 1000
    for mu in (tr["mu_short"], tr["mu_long"]):  # independent of friction and crew size
        face = _face(p)
        face["mu"] = mu
        crew = float(np.sum(mech.crews(PIECES, mech.pull_for_mu(p, mu))))
        drag = (face["C"] / tr["drag_speed_ms"] + face["L"] / tr["return_walk_ms"]) / 3600
        assert mech.trip_h_land(p, face["C"], face["L"]) == pytest.approx(drag)  # no per-crew load time
        assert mech.transport_mh(p, d, face, PIECES, 0)[1] == pytest.approx(crew * drag + rate * t)
        f = p["cooperation"]["relay_fractions"][1]
        l1, l2, _h = mech.transport_mh(p, d, face, PIECES, 2)
        assert l1 == pytest.approx(crew * (f * face["C"] / tr["drag_speed_ms"] + f * face["L"] / tr["return_walk_ms"])
                                   / 3600 + rate * t / 2)
        assert l1 + l2 == pytest.approx(crew * drag + rate * t)
    # tower base: the same loading on its whole route
    tb = {"mode": "land", "C": 2200.0, "L": 2000.0, "route": None, "legs": {}}
    crew_tb = float(np.sum(mech.crews(PIECES, tr["pull_kg_per_person"])))
    assert mtb.transport_mh(p, d, tb, PIECES, 10, 0)[1] == pytest.approx(crew_tb * drag + rate * t)


def test_flag_on_in_the_model(fixture_cfg):
    m0, m1 = model(fixture_cfg, overrides=OFF), model(fixture_cfg, overrides=ON)  # D065: explicit OFF baseline
    tr = m0.p["transport"]
    for i, a0 in m0.agents.items():
        if a0.faces[0]["mode"] != "land":
            continue
        a1 = m1.agents[i]
        x0 = sum(c.amt for t in a0.build_tasks(0, 0, 0, True)[0] if t.stage == "transport" for c in t.chunks)
        tasks, tonnes = a1.build_tasks(0, 0, 0, True)
        x1 = sum(c.amt for t in tasks if t.stage == "transport" for c in t.chunks)
        pieces, _c = mech.tower_pieces(m0.p, m0.d, a0.faces[0], a0.tower_masses(0), a0.builders)
        n_crew = float(np.sum(mech.crews(pieces, mech.pull_for_mu(m0.p, a0.faces[0]["mu"]))))
        assert x1 == pytest.approx(x0 - n_crew * tr["load_unload_h"] + m1.p["add4"]["load_ph_per_t"] * tonnes)


def test_row_that_sets_its_loading_keeps_it():
    p = mp.apply_overrides(params(ON), {"transport.load_unload_h": 0.5})
    assert p["add4"]["load_per_tonne"] is False and mech.load_unload_h(p) == 0.5 and mech.load_rate(p) == 0.0
    assert math.isclose(mech.trip_h_land(p, 0, 0) - mech.trip_h_land(params(OFF), 0, 0), 0.5 - 0.25)
