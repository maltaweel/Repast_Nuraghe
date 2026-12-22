"""OP085 O33: part 1 (SCENARIOS.md 14.10 'MH = crew x the whole-route trip on face 0'): a sea face 0 gets the sea trip,
not 0 MH; part 2 (SCENARIOS.md 12 'Quarry: the site's quarry rate x m3 x hardness', with O1): extra masonry units use
the site's technique and stone on every face."""
import math

from test_wave3_helpers import w3_model

from model import mechanisms as mech
from model import wave3 as mw3

LI = {"kg": 3000, "max_asks": 10, "fallback_seasons": 5}
WALL = {"wall": {"min_towers": 1, "perimeter_by_towers": [145.0], "height_m": 6.8, "thickness_m": 1.9, "fill": 0.8}}


def test_lintel_on_a_sea_face0(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.lintel": LI})
    a = next(iter(m.agents.values()))
    sea = {"mode": "sea", "rank": 0, "face_id": 1, "region": None, "cls": a.faces[0]["cls"], "on_outcrop": False,
           "C1": 300.0, "L1": 280.0, "C2": 150.0, "L2": 140.0, "sea_km": 5.0, "hoist_m": 0.0, "C03": 0.0}
    a.faces = [sea] + a.faces[1:]
    a.activate(0)
    tasks, _t = mw3.build_tasks(a, 0, 0, 0, True)
    lt = next(t for t in tasks if t.gate == "lintel")
    crew, mh = lt.lintel
    assert crew == math.ceil(3000 / d["pull_kg_per_person_short"] - 1e-12)
    assert math.isclose(mh, crew * mech.trip_h_sea(p, d, 300.0, 280.0, 150.0, 140.0, 5.0)) and mh > 0


def test_units_use_the_site_rule(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.extra_units": WALL})
    a = next(x for x in m.agents.values() if x.w3.units
             and len({f["face_cls"] for f in x.faces if f["mode"] == "land"}) >= 2)
    a.activate(0)
    q = []
    for fi in range(len(a.faces)):
        tasks, _t = mw3.build_tasks(a, a.towers, fi, 0, True)
        q.append(sum(c.amt for t in tasks for c in t.chunks if c.label == "quarry"))
    assert len(set(q)) == 1
    f0 = a.faces[0]
    assert math.isclose(q[0], mech.quarry_base_ph(p, d, f0["face_on_outcrop"], f0["face_cls"])
                        / d["stone_m3_per_tower"] * a.w3.units[0]["m3"])
