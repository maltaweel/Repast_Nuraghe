"""Transport: trip formula with min haul, crews ceil(mass/pull) by mu (rails), sea trip, hoist, relay legs,
face choice among the site's faces."""
import math

import numpy as np
import pytest

from model import mechanisms as mech


def _lu(p):
    """Spec addendum 4 L3 (add4.load_per_tonne ON for every row, D065): load_unload_h per crew member counts as 0."""
    return 0.0 if p["add4"]["load_per_tonne"] else p["transport"]["load_unload_h"]


def _load(p, pieces, part=1.0):
    """Spec addendum 4 L3: load + unload = add4.load_ph_per_t x tonnes moved on a trip (half on a relay leg)."""
    rate = p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0
    return rate * float(np.sum(pieces)) / 1000 * part


def test_trip_land_min_haul(pd_):
    p, _ = pd_
    tr = p["transport"]
    mh = tr["min_haul_flatm"]  # 15 by the spec addendum ADD-2 (OP085)
    lu = _lu(p)
    exp = mh / tr["drag_speed_ms"] / 3600 + mh / tr["return_walk_ms"] / 3600 + lu
    assert mech.trip_h_land(p, 0, 0) == pytest.approx(exp)
    assert mech.trip_h_land(p, 5000, 4000) == pytest.approx(
        5000 / tr["drag_speed_ms"] / 3600 + 4000 / tr["return_walk_ms"] / 3600 + lu)


def test_relay_leg_no_min_half_load(pd_):
    p, _ = pd_
    tr = p["transport"]
    assert mech.trip_h_leg(p, 50, 40) == pytest.approx(
        50 / tr["drag_speed_ms"] / 3600 + 40 / tr["return_walk_ms"] / 3600 + _lu(p) / 2)  # L3: half on a leg


def test_rails_and_crews(pd_):
    p, d = pd_
    assert mech.land_mu(p, 999) == p["transport"]["mu_short"]
    assert mech.land_mu(p, 1001) == p["transport"]["mu_long"]
    assert mech.pull_for_mu(p, p["transport"]["mu_long"]) == pytest.approx(d["pull_kg_per_person_long"])
    assert list(mech.crews(np.array([78.0, 79.0, 600.0]), d["pull_kg_per_person_short"])) == [1, 2, 8]


def test_sea_trip_and_hoist(pd_):
    p, d = pd_
    tr, sea = p["transport"], p["sea"]
    t = mech.trip_h_sea(p, d, 50, 60, 300, 280, 10.0)
    mh = tr["min_haul_flatm"]
    exp = ((max(50, mh) + 300) / tr["drag_speed_ms"] + (max(60, mh) + 280) / tr["return_walk_ms"]) / 3600 \
        + 2 * sea["transfer_h"] \
        + d["boat_factor"] * 2 * 10.0 * 1000 / (sea["sea_kn"] * sea["knot_ms"]) / 3600
    assert t == pytest.approx(exp)
    face = {"mode": "sea", "C1": 50, "L1": 60, "C2": 300, "L2": 280, "sea_km": 10.0, "hoist_m": 3.0}
    pieces = np.array([500.0, 1500.0])
    l1, l2, h = mech.transport_mh(p, d, face, pieces, 0)
    land, boat = mech.trip_h_sea_parts(p, d, 50, 60, 300, 280, 10.0)
    assert land + boat == pytest.approx(t)
    # O8: land legs crewed at mu 0.38 (7 + 19), the boat leg at pull_kg_per_person 100 kg (5 + 15)
    assert l1 == 0 and l2 == pytest.approx((7 + 19) * land + (5 + 15) * boat)
    assert h == pytest.approx(2 * 3.0 * d["hoist_ph_per_block_m"])


def test_relay_split(pd_):
    p, d = pd_
    f = p["cooperation"]["relay_fractions"][1]
    face = {"mode": "land", "C": 2000.0, "L": 1800.0, "C03": 1900.0, "mu": 0.38,
            "legs": {fr: (fr * 2000, fr * 1800, (1 - fr) * 2000, (1 - fr) * 1800) for fr in p["cooperation"]["relay_fractions"]}}
    face["mu"] = mech.land_mu(p, face["L"])
    pieces = np.array([450.0] * 10)
    crew = np.ceil(450.0 / mech.pull_for_mu(p, face["mu"])) * 10
    l1, l2, _ = mech.transport_mh(p, d, face, pieces, 2)
    # addendum 4 L3: + load_ph_per_t x tonnes per trip, half on each relay leg
    assert l1 == pytest.approx(crew * mech.trip_h_leg(p, f * 2000, f * 1800) + _load(p, pieces, 0.5))
    assert l2 == pytest.approx(crew * mech.trip_h_leg(p, (1 - f) * 2000, (1 - f) * 1800) + _load(p, pieces, 0.5))
    _, whole, _ = mech.transport_mh(p, d, face, pieces, 0)
    assert whole == pytest.approx(crew * mech.trip_h_land(p, 2000, 1800) + _load(p, pieces))
    assert mech.relay_eligible(p, face)
    face["C03"] = p["cooperation"]["relay_min_flatm"]
    assert mech.relay_eligible(p, face)  # O23: 'no relay on routes cheaper than this' -> 300 qualifies
    face["C03"] = p["cooperation"]["relay_min_flatm"] - 1
    assert not mech.relay_eligible(p, face)


def test_face_choice_prior_is_cheapest(pd_, fixture_cfg):
    """Q prior = minus the estimated own MH per face: the greedy choice is the cheapest face."""
    from conftest import build_model
    m = build_model(fixture_cfg)
    for a in m.agents.values():
        a.activate(0)
        est = [a.est_own_h(a.build_tasks(0, i, 0, True)[0]) for i in range(len(a.faces))]
        assert int(np.argmax(a.q_face)) == int(np.argmin(est))


def test_faces_use_site_mu(pd_, fixture_cfg):
    from conftest import build_model
    import pandas as pd
    m = build_model(fixture_cfg)
    p = m.p
    df = pd.read_parquet(fixture_cfg.parent / "data/processed/site_faces.parquet")
    for a in m.agents.values():
        r0 = df[(df.UID == a.UID) & (df.face_rank == 0) & (df["mode"] == "land")].iloc[0]
        site_rails = r0.L_m > p["transport"]["long_min_haul_m"]  # O1: the site's rule (its rank-0 row) for every face
        for f in a.faces:
            if f["mode"] != "land":
                continue
            r = df[(df.UID == a.UID) & (df.face_rank == f["rank"]) & (df["mode"] == "land")].iloc[0]
            assert f["C"] == (r.C01 if site_rails else r.C038) and f["rails"] == site_rails
