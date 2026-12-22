"""OP085 O1 (PARAMETERS.md 19, 22, 60, 64): technique (joints / scree), stone (mass factor, hardness) and friction
(dry ground / rails) are fixed once per site from its own row (rank-0 land face) and apply to every face it uses."""
from audit_helpers import isclose, land_face, model, params

from model import inputs
from model import mechanisms as mech


def test_site_rule_applied_to_every_face():
    p = params()
    f0 = land_face(0, 11, "granite", 0.0, 0, 0, 0, on=True)  # the site sits on its granite outcrop, dry ground
    f1 = land_face(1, 12, "limestone/marble", 2500.0, 2400, 2700, 3000)  # own rule would be rails, other stone
    assert f1["rails"]
    inputs.apply_site_rule(p, [f0, f1])
    assert f1["cls"] == "granite" and f1["on_outcrop"] and f1["face_cls"] == "limestone/marble"
    assert not f1["rails"] and f1["mu"] == p["transport"]["mu_short"] and f1["C"] == 2700  # C038 on the site's rule
    fr = p["cooperation"]["relay_fractions"][0]
    c1, l1, c2, l2 = f1["legs"][fr]
    assert isclose(c1, fr * 3000 * 2700 / 3000) and isclose(l1, fr * 2500.0)  # legs re-priced, lengths kept
    # the other way round: a rails site prices a short face on rails
    g0 = land_face(0, 21, "basalt", 1500.0, 1400, 1600, 1900)
    g1 = land_face(1, 22, "basalt", 800.0, 1500, 1700, 2100)
    inputs.apply_site_rule(p, [g0, g1])
    assert g1["rails"] and g1["C"] == 2100 and g1["mu"] == p["transport"]["mu_long"]


def test_stage_labour_and_masses_follow_the_site(fixture_cfg):
    m = model(fixture_cfg)
    a = next(x for x in m.agents.values()
             if len([f for f in x.faces if f["mode"] == "land"]) >= 2
             and len({f["face_cls"] for f in x.faces if f["mode"] == "land"}) >= 2)
    a.activate(0)
    i = next(k for k, f in enumerate(a.faces) if f["mode"] == "land" and f["face_cls"] != a.faces[0]["face_cls"])
    t0, tonnes0 = a.build_tasks(0, 0, 0, True)
    ti, tonnesi = a.build_tasks(0, i, 0, True)
    q = lambda ts: sum(c.amt for t in ts for c in t.chunks if c.label == "quarry")  # noqa: E731
    d_ = lambda ts: sum(c.amt for t in ts for c in t.chunks if c.label == "dress")  # noqa: E731
    assert q(t0) == q(ti) and d_(t0) == d_(ti)  # site technique and site hardness on every face
    assert q(t0) == mech.quarry_base_ph(a.p, a.d, a.faces[0]["face_on_outcrop"], a.faces[0]["face_cls"])
    assert tonnes0 == tonnesi  # site mass factor on every face (blocks are not rescaled by the face's stone)
    assert all(f["rails"] == a.faces[0]["rails"] for f in a.faces if f["mode"] == "land")
