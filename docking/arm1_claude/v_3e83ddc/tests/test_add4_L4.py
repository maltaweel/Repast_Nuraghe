"""ADD-4 L4 (flag add4.sea_priced_as_charged, default off; model side only, the sea tables are the supervisor's v16
sets). Flag off: the sea rule of PARAMETERS.md 140-141 exactly (land legs at mu_short crews, boat leg at
pull_kg_per_person, 2 x transfer_h per crew). Flag on: the sea face is priced the way it is charged: land legs on the
site's own rails / dry rule where the table gives the leg's mu-0.1 cost (haul_flatm01_1 / _2), a load + unload per
tonne (load_ph_per_t) at each landing instead of transfer_h; the face choice (Q prior) uses this same charged cost."""
import numpy as np
import pandas as pd
import pytest
from audit_helpers import land_face, model, params

from model import inputs
from model import mechanisms as mech
from model import params as mp

ON = {"add4.sea_priced_as_charged": True}
PIECES = np.array([500.0, 1500.0, 2400.0])


def _sea(**kw):
    f = {"mode": "sea", "rank": 0, "face_id": 77, "cls": "granite", "on_outcrop": False, "region": None,
         "C1": 400.0, "L1": 380.0, "C2": 1500.0, "L2": 1400.0, "sea_km": 8.0, "hoist_m": 2.0, "C03": 0.0}
    f.update(kw)
    return f


def test_flag_off_is_the_sea_rule(pd_):
    p, d = pd_
    assert p["add4"]["sea_priced_as_charged"] is False
    f = _sea(C1_rails=900.0, C2_rails=2500.0)
    inputs.apply_site_rule(p, [land_face(0, 1, "granite", 2500.0, 2400, 2600, 3000, p=p), f], L038=2500.0)
    assert "leg_rails" not in f
    tr, sea = p["transport"], p["sea"]
    land = ((f["C1"] + f["C2"]) / tr["drag_speed_ms"] + (f["L1"] + f["L2"]) / tr["return_walk_ms"]) / 3600 \
        + 2 * sea["transfer_h"]
    boat = d["boat_factor"] * 2 * f["sea_km"] * 1000 / (sea["sea_kn"] * sea["knot_ms"]) / 3600
    want = np.ceil(PIECES / d["pull_kg_per_person_short"]).sum() * land \
        + np.ceil(PIECES / tr["pull_kg_per_person"]).sum() * boat
    assert mech.sea_transport_mh(p, d, f, PIECES)[0] == pytest.approx(want, rel=1e-14)


def test_flag_on_priced_as_charged(pd_):
    _p, d = pd_
    p = params(ON)
    tr, sea = p["transport"], p["sea"]
    rate = p["add4"]["load_ph_per_t"]
    boat = d["boat_factor"] * 2 * 8.0 * 1000 / (sea["sea_kn"] * sea["knot_ms"]) / 3600
    cb = np.ceil(PIECES / tr["pull_kg_per_person"]).sum()
    # a rails site (L038 > long_min_haul_m, D058) whose sea table gives the legs' mu-0.1 cost: legs on rails
    f = _sea(C1_rails=900.0, C2_rails=2500.0)
    inputs.apply_site_rule(p, [land_face(0, 1, "granite", 2500.0, 2400, 2600, 3000, p=p), f], L038=2500.0)
    assert f["leg_rails"] == (True, True)
    cr = np.ceil(PIECES / d["pull_kg_per_person_long"]).sum()
    legs = ((900.0 + 2500.0) / tr["drag_speed_ms"] + (380.0 + 1400.0) / tr["return_walk_ms"]) / 3600
    want = cr * legs + cb * boat + 2 * rate * PIECES.sum() / 1000  # no transfer_h; loading per tonne at 2 landings
    assert mech.sea_transport_mh(p, d, f, PIECES)[0] == pytest.approx(want)
    # a dry site: legs at mu_short crews on the dry cost, loading per tonne
    g = _sea(C1_rails=900.0, C2_rails=2500.0)
    inputs.apply_site_rule(p, [land_face(0, 1, "granite", 300.0, 300, 320, 400, p=p), g], L038=300.0)
    assert g["leg_rails"] == (False, False)
    cs = np.ceil(PIECES / d["pull_kg_per_person_short"]).sum()
    legs = ((400.0 + 1500.0) / tr["drag_speed_ms"] + (380.0 + 1400.0) / tr["return_walk_ms"]) / 3600
    assert mech.sea_transport_mh(p, d, g, PIECES)[0] == pytest.approx(cs * legs + cb * boat
                                                                       + 2 * rate * PIECES.sum() / 1000)
    # no mu-0.1 leg cost in the table (v15): the legs stay on dry ground
    h = _sea()
    inputs.apply_site_rule(p, [land_face(0, 1, "granite", 2500.0, 2400, 2600, 3000, p=p), h], L038=2500.0)
    assert h["leg_rails"] == (False, False)


def test_sea_table_rails_columns(tmp_path):
    src = pd.read_csv(inputs.Path(__file__).resolve().parents[1] / "data/inputs/sea_sets_v15b/headline/sites_haul_sea2kn.csv")
    src = src[src["mode"] == "sea"].head(3).copy()
    assert not set(inputs.SEA_RAILS_COLS) & set(src.columns)  # v15 has none
    src["haul_flatm01_1"], src["haul_flatm01_2"] = 111.0, 222.0
    fp = tmp_path / "sites_haul_sea2kn.csv"
    src.to_csv(fp, index=False)
    out = inputs.load_reference_sea_faces(fp, set(src["UID"]))
    assert all(f["C1_rails"] == 111.0 and f["C2_rails"] == 222.0 for f in out.values())


def test_face_choice_on_the_charged_cost(fixture_cfg):
    m0, m1 = model(fixture_cfg), model(fixture_cfg, overrides=ON)
    n = 0
    for i, a in m1.agents.items():
        k = next((j for j, f in enumerate(a.faces) if f["mode"] == "sea"), None)
        if k is None:
            continue
        a.activate(0)
        m0.agents[i].activate(0)
        tasks, tonnes = a.build_tasks(0, k, 0, True)
        assert a.qd["face"][k] == pytest.approx(-a.est_own_h(tasks) / tonnes)  # the prior = the charged cost
        pieces, _c = a.pieces_of(0, a.faces[k], a.tower_masses(0))
        haul = sum(c.amt for t in tasks if t.stage == "transport" for c in t.chunks)
        mh, hoist = mech.sea_transport_mh(m1.p, m1.d, a.faces[k], pieces)
        assert haul == pytest.approx(mh + hoist)
        assert a.qd["face"][k] != m0.agents[i].qd["face"][k]  # flag on changes the sea price
        n += 1
    assert n > 0


def test_row_that_sets_transfer_h_keeps_it():
    p = mp.apply_overrides(params(ON), {"sea.transfer_h": 1})
    assert p["add4"]["sea_priced_as_charged"] is False and mech.transfer_h(p) == 1
