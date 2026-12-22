"""Wave 3 (D049): haul variants, SCENARIOS.md 16.1 (pull_kg, moves:c03, speed_ms, load_ph_per_t, wet profiles,
walked blocks), 16.2 short haul per tonne; wet move costs are read from the provided rasters at the route moves."""
import math

import numpy as np
import pandas as pd

from test_wave3_helpers import w3_model

from conftest import ROOT
from model import mechanisms as mech
from model import wave3 as mw3


def _agent(cfg, ov, pick=lambda a: True, prep=None):
    m, p, d, _ = w3_model(cfg, ov, prep=prep)
    a = next(a for i, a in sorted(m.agents.items()) if pick(a))
    return a, p, d


def _crews(pieces, pull):
    return float(np.sum(np.ceil(pieces / pull)))


def test_pull_moves_speed_load(fixture_cfg):
    hp = {"short": {"pull_kg": 50.0, "moves": "c03", "speed_ms": 0.447, "load_ph_per_t": 1.2}}
    a, p, d = _agent(fixture_cfg, {"switch.haul_profile": hp},
                     lambda a: a.faces[0]["mode"] == "land" and not a.faces[0]["rails"])
    face = a.faces[0]
    face["legs03"] = {f: (f * face["C03"], f * face["L"], (1 - f) * face["C03"], (1 - f) * face["L"])
                      for f in p["cooperation"]["relay_fractions"]}
    masses = a.tower_masses(0, face)
    pieces, cuts = mw3.tower_pieces(a, face, masses)
    k = mech.split_counts(masses, 50.0, a.builders)
    assert len(pieces) == int(k.sum())  # 16.1: pull_kg also sizes the splits
    t = float(masses.sum()) / 1000
    l1, l2 = mw3.land_haul(a, face, pieces, 0, t)
    C, L = max(face["C03"], p["transport"]["min_haul_flatm"]), max(face["L"], p["transport"]["min_haul_flatm"])
    assert math.isclose(l2, _crews(pieces, 50.0) * (C / 0.447 + L / 1.39) / 3600 + t * 1.2)
    l1, l2 = mw3.land_haul(a, face, pieces, 2, t)
    c1, ll1, c2, ll2 = face["legs03"][0.5]
    assert math.isclose(l1, _crews(pieces, 50.0) * (c1 / 0.447 + ll1 / 1.39) / 3600 + t * 0.6)
    # the rails rule is untouched by a short-only profile
    a, p, d = _agent(fixture_cfg, {"switch.haul_profile": hp}, lambda a: a.faces[0]["mode"] == "land"
                     and a.faces[0]["rails"])
    face = a.faces[0]
    pieces, _ = mw3.tower_pieces(a, face, a.tower_masses(0, face))
    # spec addendum 4 L3: both book load_ph_per_t x the tonnes moved, so land_haul gets the real tonnes
    t = float(pieces.sum()) / 1000
    assert math.isclose(mw3.land_haul(a, face, pieces, 0, t)[1], mech.transport_mh(p, d, face, pieces, 0)[1])


def test_wet_profiles(fixture_cfg):
    for mode, share in (("all", 1.0), ("route_share", 0.35)):
        wet = {"mu": 0.228, "moves": "c0228", "mode": mode, "key": "wet500"}

        def prep(st, sites, faces):
            st.wet_share = np.full(len(sites), share)
            for lst in faces.values():
                for f in lst:
                    if f["mode"] == "land":
                        f["C_wet"] = 0.7 * f["C"]
                        f["legs_wet"] = {x: (0.7 * v[0], v[1], 0.7 * v[2], v[3]) for x, v in f["legs"].items()}

        a, p, d = _agent(fixture_cfg, {"switch.haul_profile": {"wet": wet}},
                         lambda a: a.faces[0]["mode"] == "land" and not a.faces[0]["rails"] and a.faces[0]["C"] > 300,
                         prep)
        face = a.faces[0]
        masses = a.tower_masses(0, face)
        pieces, _ = mw3.tower_pieces(a, face, masses)
        dry_pull = 30 / 0.38
        if mode == "route_share":  # splits use the dry pull
            assert len(pieces) == int(mech.split_counts(masses, dry_pull, a.builders).sum())
        # spec addendum 4 L3 (load_per_tonne ON, D065): trip_h_land has load_unload_h = 0 and each of the dry and
        # wet trips books load_ph_per_t x the tonnes moved (the real tonnes of the pieces)
        t = float(pieces.sum()) / 1000
        load = t * (p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0)
        dry = _crews(pieces, dry_pull) * mech.trip_h_land(p, face["C"], face["L"]) + load
        wl = _crews(pieces, 30 / 0.228) * mech.trip_h_land(p, face["C_wet"], face["L"]) + load
        assert math.isclose(mw3.land_haul(a, face, pieces, 0, t)[1], (1 - share) * dry + share * wl)


def test_walked_blocks(fixture_cfg):
    wk = {"kg_per_person": 241.67, "min_crew": 3, "speed_ms": 0.041667, "load_h": 0.25, "min_kg": 1000}
    a, p, d = _agent(fixture_cfg, {"switch.haul_profile": {"walk": wk}},
                     lambda a: a.faces[0]["mode"] == "land" and a.builders >= 8 and a.faces[0]["C"] < 400)
    pieces = np.array([500.0, 1200.0, 2000.0, 3000.0])
    pull = mech.pull_for_mu(p, a.faces[0]["mu"])
    mh = p["transport"]["min_haul_flatm"]
    # spec addendum 4 L3 + addendum 8 A3 (8b M4): the per-piece min() compares the trips without the per-tonne
    # loading (trip_h_land has load_unload_h = 0 under L3); load_ph_per_t x the tower's tonnes is booked once.
    # The site's own face (every piece sledged) and the same face with a cheap C and a long walk back L (the big
    # sledge crews walk back: some pieces ARE walked)
    t = float(pieces.sum()) / 1000
    rate = p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0
    n_walked = []
    for face in (a.faces[0], dict(a.faces[0], C=15.0, L=5000.0)):
        trip = mech.trip_h_land(p, face["C"], face["L"])
        C, L = max(face["C"], mh), max(face["L"], mh)  # OP085 O24: trip(C, L, part, speed, load) at the walking speed
        wt = C / 0.041667 / 3600 + L / 1.39 / 3600 + 0.25
        want, walked = t * rate, 0
        for m in pieces:
            sl = math.ceil(m / pull) * trip
            cw = max(3, math.ceil(m / 241.67))
            ok = m >= 1000 and cw <= a.builders
            want += min(sl, cw * wt) if ok else sl
            walked += ok and cw * wt < sl
        n_walked.append(walked)
        assert math.isclose(mw3.land_haul(a, face, pieces, 0, t)[1], want)
    assert n_walked[0] == 0 and n_walked[1] >= 1


def test_short_haul_per_tonne(fixture_cfg):
    a, p, d = _agent(fixture_cfg, {"switch.carry": {"ph_per_t": 4.1667, "max_m": 200.0}},
                     lambda a: a.faces[0]["mode"] == "land" and a.faces[0]["L"] <= 200)
    face = a.faces[0]
    assert mw3.land_haul(a, face, np.array([1000.0]), 0, 1350.0) == (0.0, 1350.0 * 4.1667)
    face = dict(face, L=250.0)
    l1, l2 = mw3.land_haul(a, face, np.array([1000.0]), 0, 1350.0)
    assert l2 == mech.transport_mh(p, d, face, np.array([1000.0]), 0)[1]


def test_raster_moves_reproduce_the_stored_route_costs():
    """read_moves on the mu-0.3 raster reproduces every stored move cost of scripts/prep_routes.py: the same reading
    gives the wet move costs from the provided rasters."""
    z = np.load(ROOT / "data/processed/site_routes.npz")
    sel = np.arange(0, len(z["cell"]), 7)
    c = mw3.read_moves(ROOT / "data/inputs/costsurface/sardinia_drag_cost_8dir_mu03_25832_int.tif",
                       z["cell"][sel].astype(np.int64), z["dir"][sel].astype(np.int64))
    assert np.array_equal(c, z["c03"][sel].astype(np.int64))
    w = mw3.read_moves(ROOT / "data/inputs/extra/sardinia_drag_cost_8dir_mu0228_25832_int.tif",
                       z["cell"][sel].astype(np.int64), z["dir"][sel].astype(np.int64))
    assert (w > 0).all()
    # orthogonal moves of mu-0.3 cost 30 are near-flat (|t| < 0.005) and cost 29-31 at mu 0.228 (the bands line up
    # with the stored directions; a diagonal move of cost 30 is a downhill one: 25-27 at mu 0.228)
    dr = z["dir"][sel]
    flat = (c == 30) & np.isin(dr, [1, 3, 5, 7])
    assert flat.sum() > 1000 and np.mean(np.isin(w[flat], [29, 30, 31])) > 0.99
    s = pd.read_csv(ROOT / "data/inputs/extra/site_wetground.csv")
    assert set(s.columns) >= {"UID", "wet500", "sandwet500"} and len(s) == 7167
