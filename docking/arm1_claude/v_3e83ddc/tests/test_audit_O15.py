"""OP085 O15 (PARAMETERS.md 115 'distinct quarry faces (outcrop regions)', 173 setup_mh 'to open a fresh quarry face'):
a reference sea face whose quarry cell lies on an outcrop region the site already opened is the same face (no second
setup; imitation by region). The region comes from scripts/prep_sea_regions.py (the face table's numbering)."""
import pandas as pd

from model import inputs
from model import mechanisms as mech


def test_sea_face_region_and_key(tmp_path):
    sea = pd.DataFrame([{"UID": "NIDX", "mode": "sea", "quarry_row": 10, "quarry_col": 20, "quarry_region": 999,
                         "quarry_stone": "basalt", "haul_flatm_1": 10, "haul_m_1": 10, "haul_flatm_2": 10,
                         "haul_m_2": 10, "sea_km": 1.0, "hoist_m": 0.0, "sea_trip_h": 1.0}])
    sp = tmp_path / "sites_haul_sea2kn.csv"
    sea.to_csv(sp, index=False)
    rp = tmp_path / "sea_face_regions.csv"
    pd.DataFrame([{"quarry_row": 10, "quarry_col": 20, "quarry_stone": "basalt", "face_id": 42}]).to_csv(rp, index=False)
    f = inputs.load_reference_sea_faces(sp, {"NIDX"}, rp)["NIDX"]
    assert f["region"] == 42 and f["face_id"] == 999
    land = {"mode": "land", "face_id": 42, "region": 42}
    assert mech.face_key(f) == mech.face_key(land)
    g = inputs.load_reference_sea_faces(sp, {"NIDX"}, None)["NIDX"]  # without the map: a region of its own
    assert mech.face_key(g) != mech.face_key(land)


def test_no_second_setup_on_the_same_region(fixture_cfg):
    from audit_helpers import model
    m = model(fixture_cfg)
    a = next(iter(m.agents.values()))
    a.activate(0)
    land = a.faces[0]
    sea = {"mode": "sea", "rank": 0, "face_id": 7777, "region": mech.face_key(land)[1], "cls": land["cls"],
           "on_outcrop": False, "C1": 10.0, "L1": 10.0, "C2": 10.0, "L2": 10.0, "sea_km": 1.0, "hoist_m": 0.0, "C03": 0.0}
    a.faces = a.faces + [sea]
    s0, _ = a.face_setup(land, False)
    s1, _ = a.face_setup(sea, False)
    assert s0 == a.p["cooperation"]["setup_mh"] and s1 == 0.0
