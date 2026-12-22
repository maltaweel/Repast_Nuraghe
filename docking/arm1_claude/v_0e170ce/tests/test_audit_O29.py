"""OP085 O29 (SCENARIOS.md 14.12 'sites ... whose route rule is rails' + PARAMETERS.md 22, with O1): carts follow the
SITE's route rule, on every face it uses."""
from test_wave3_helpers import w3_model

from model import wave3 as mw3

C = {"min_towers": 2, "payload_t": 5.0, "men_per_wagon": 6, "loaded_ms": 0.46389, "empty_ms": 0.69444,
     "load_ph_per_t": 1.2}


def test_carts_by_the_site_rule(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.carts": C})
    a = next(x for x in m.agents.values() if x.towers >= 2 and not x.faces[0]["rails"]
             and any(f["mode"] == "land" and f["L"] > p["transport"]["long_min_haul_m"] for f in x.faces))
    far = next(f for f in a.faces if f["mode"] == "land" and f["L"] > p["transport"]["long_min_haul_m"])
    assert not far["rails"]  # a dry-ground site: no rails, hence no carts, also on its long face
    pieces, _ = mw3.tower_pieces(a, far, a.tower_masses(0, far))
    from model import mechanisms as mech
    assert mw3.land_haul(a, far, pieces, 0, 10.0)[1] == mech.transport_mh(p, d, far, pieces, 0)[1]
