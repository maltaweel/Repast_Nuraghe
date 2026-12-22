"""OP085 O8 (PARAMETERS.md 141 sea_face_crews: land legs crews at mu 0.38, boat leg crews at pull_kg_per_person)."""
import numpy as np
import pytest

from model import mechanisms as mech


def test_sea_face_crews_split(pd_):
    p, d = pd_
    face = {"mode": "sea", "C1": 50, "L1": 60, "C2": 300, "L2": 280, "sea_km": 10.0, "hoist_m": 0.0}
    pieces = np.array([500.0, 1500.0])
    land, boat = mech.trip_h_sea_parts(p, d, 50, 60, 300, 280, 10.0)
    _l1, mh, _h = mech.transport_mh(p, d, face, pieces, 0)
    land_crew = np.ceil(pieces / (p["transport"]["f_person_kgf"] / p["transport"]["mu_short"])).sum()
    boat_crew = np.ceil(pieces / p["transport"]["pull_kg_per_person"]).sum()
    assert mh == pytest.approx(land_crew * land + boat_crew * boat)
    assert boat_crew < land_crew
