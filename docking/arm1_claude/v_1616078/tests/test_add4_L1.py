"""ADD-4 L1 (docs/audit/ADD-4_logic_fixes.md; flag add4.rails_cost_choice, default off, supervisor 14:16): rails are a
choice with a cost. Flag off: the D058 rule exactly (rails iff the site's dry-ground route L038 > long_min_haul_m, no
laying). Flag on: every site takes the cheaper of dry ground and rails (+ rail_lay_mh_per_m x route length, paid once
per site route, shared over its towers, booked to transport) on face 0's route, for every face and leg; the near-site
rule keeps its own 1,000 m test on L038."""
import math

import numpy as np
from audit_helpers import land_face, model, params

from model import inputs
from model import mechanisms as mech
from model import params as mp
from model.run import add4_record

ON = {"add4.rails_cost_choice": True}


def _site(p):
    """A short flat site (dry by the threshold) and a long steep one (rails by the threshold)."""
    short = [land_face(0, 1, "granite", 600.0, 620, 650, 700, p=p), land_face(1, 2, "granite", 1500.0, 1400, 1500, 1800, p=p)]
    steep = [land_face(0, 3, "granite", 1500.0, 1400, 1450, 9000, p=p), land_face(1, 4, "granite", 900.0, 900, 950, 1100, p=p)]
    return short, steep


def test_flag_off_is_the_D058_rule():
    p = params()
    assert p["add4"]["rails_cost_choice"] is False and p["add4"]["rail_lay_mh_per_m"] == 2.0
    short, steep = _site(p)
    inputs.apply_site_rule(p, short, L038=600.0, towers=3)
    inputs.apply_site_rule(p, steep, L038=1500.0, towers=3)
    assert not any(f["rails"] for f in short) and all(f["rails"] for f in steep)  # L038 > long_min_haul_m
    assert all(f["C"] == f["C038"] for f in short) and all(f["C"] == f["C01"] for f in steep)
    assert "l1_rails" not in short[0] and mech.rail_lay_mh(p, steep[0], 3) == 0.0


def test_flag_on_takes_the_cheaper_rule_per_site():
    p = params(ON)
    short, steep = _site(p)
    inputs.apply_site_rule(p, short, L038=600.0, towers=3)
    inputs.apply_site_rule(p, steep, L038=1500.0, towers=3)
    # the short flat route goes on rails (crews 300 kg/person beat laying), the steep long one stays on dry ground
    assert all(f["rails"] and f["C"] == f["C01"] for f in short)
    assert not any(f["rails"] for f in steep) and all(f["C"] == f["C038"] for f in steep)
    assert short[0]["l1_rails"] and not short[0]["l1_rails_threshold"]
    assert steep[0]["l1_rails_threshold"] and not steep[0]["l1_rails"]
    # the comparison, priced independently: expected crew-trips x trip time, rails plus laying of the whole route
    tr, s = p["transport"], p["stone"]
    mf = mech.mass_factor(p, "granite")
    # spec addendum 4 L3 (add4.load_per_tonne ON for every row, D065): + load_ph_per_t x tonnes hauled, the same
    # under both rules (scenarios/spec_addendum.yaml add4.load_ph_per_t)
    rate = p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0
    for f0, (C038, C01, L) in ((short[0], (650, 700, 600.0)), (steep[0], (1450, 9000, 1500.0))):
        kg = s["tonnes_per_tower"] * 1000 * mf * 3
        dry = kg * mech.expected_crews_per_kg(p, mf, tr["f_person_kgf"] / tr["mu_short"]) * mech.trip_h_land(p, C038, L) \
            + rate * kg / 1000
        rail = kg * mech.expected_crews_per_kg(p, mf, tr["f_person_kgf"] / tr["mu_long"]) * mech.trip_h_land(p, C01, L) \
            + p["add4"]["rail_lay_mh_per_m"] * L + rate * kg / 1000
        assert math.isclose(f0["l1_dry_mh"], dry, rel_tol=1e-12) and math.isclose(f0["l1_rails_mh"], rail, rel_tol=1e-12)
        assert f0["l1_rails"] == (rail < dry)


def test_expected_crews_match_the_block_rule():
    p = params(ON)
    rng = np.random.default_rng(5)
    s = p["stone"]
    for cls in ("granite", "limestone/marble"):
        mf = mech.mass_factor(p, cls)
        m = np.clip(rng.lognormal(math.log(s["block_median_kg"] * mf), s["block_sigma"], 2_000_000),
                    s["block_min_kg"] * mf, s["block_max_kg"] * mf)
        for pull in (p["transport"]["f_person_kgf"] / p["transport"]["mu_short"],
                     p["transport"]["f_person_kgf"] / p["transport"]["mu_long"]):
            mc = np.ceil(m / pull).sum() / m.sum()
            assert math.isclose(mech.expected_crews_per_kg(p, mf, pull), mc, rel_tol=2e-3)


def test_laying_booked_to_transport_and_rule_on_every_face(fixture_cfg):
    m = model(fixture_cfg, overrides=ON)
    m0 = model(fixture_cfg)
    lay = m.p["add4"]["rail_lay_mh_per_m"]
    n_rail = 0
    for i, a in m.agents.items():
        land = [f for f in a.faces if f["mode"] == "land"]
        assert all(f["rails"] == land[0]["l1_rails"] for f in land)  # the site's rule on every land face
        assert a.near == m0.agents[i].near  # ADD-1 unchanged (its own test on L038)
        f0 = land[0]
        if not f0["rails"]:
            continue
        n_rail += 1
        tasks, _t = a.build_tasks(0, a.faces.index(f0), 0, True)
        tr = [c.amt for t in tasks if t.stage == "transport" for c in t.chunks]
        want = lay * max(f0["L"], m.p["transport"]["min_haul_flatm"]) / a.towers
        assert math.isclose(mech.rail_lay_mh(m.p, f0, a.towers), want) and any(math.isclose(x, want) for x in tr)
    assert n_rail > 0


def test_signature_record_counts(fixture_cfg):
    from model import inputs as mi
    p = mp.apply_overrides(params(), ON)
    c = mi.load_config(fixture_cfg)
    paths = mi.model_paths(c)
    sites, _ = mi.load_sites(paths)
    faces, _ = mi.load_faces(p, paths, list(sites["UID"]), towers=dict(zip(sites["UID"], sites["TWR_N"])))
    r = add4_record(p, sites, faces, True)
    assert r["flags"]["rails_cost_choice"] and r["L1"]["n_sites"] == len(sites)
    L038 = mi.site_rails_L038(paths)
    assert r["L1"]["n_sites_rails_before"] == sum(L038[u] > p["transport"]["long_min_haul_m"] for u in sites["UID"])
    assert r["L1"]["n_sites_rails_after"] == sum(faces[u][0]["rails"] for u in sites["UID"])


def test_row_threshold_keeps_its_rule():
    p = mp.apply_overrides(params(ON), {"transport.long_min_haul_m": 2000})
    assert p["add4"]["rails_cost_choice"] is False  # a row that sets the rails threshold keeps it
