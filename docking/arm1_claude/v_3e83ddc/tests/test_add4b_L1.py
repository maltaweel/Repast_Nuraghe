"""ADD-4 L1 (docs/audit/ADD-4_logic_fixes.md), engine B: in the realistic rule (SCENARIOS.md 19.6, SC:879-880) rails
are a choice with a cost, not a 1,000 m threshold. Every site takes the cheaper of dry ground (mu 0.38 row,
f_person_kgf/0.38 kg per person) and rails (mu 0.1 row, 300 kg per person) PLUS rail laying
(transport.rail_lay_mh_per_m = 2.0 MH per metre of the rails route, once per site, booked to transport).
"Cheaper" = expected total transport MH of the site's towers (all trips + L3 loading + laying), before the run.
realistic_oxen has no rails: it keeps long_min_haul_m (see docs/audit/ADD4_response_engineB.md).
Flag add4.rails_cost_choice (default OFF = the 19.6 threshold rule exactly as before ADD-4)."""
import math

import numpy as np
import pandas as pd
import pytest

from engineb_helpers import resolve, synthetic_sites, synthetic_spec
from model_b import haul

DRY_TO_RAILS = "NID1697100"   # mu 0.38 route 157 m: dry ground under the old 1,000 m threshold


@pytest.fixture(scope="module")
def sites():
    from model_b.run import load_sites
    return load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})


ON = {"add4.rails_cost_choice": True}


def spec(tmp_path, sites, ov=None, name="real", flag=True):
    p, _ = resolve(tmp_path, {"daybased.lit_rules": "realistic", **(ON if flag else {}), **(ov or {})},
                   family="daybased_literature", name=name)
    return haul.site_specs(p, sites)[0].set_index("UID"), p


def hand_mh(p, tonnes, C, L, cls, pull):
    """Independent re-statement of the expected transport MH of one route row (not the model's code). Loading as
    in effect: L3 off -> load_unload_h per crew member (0.25), L3 on -> 1.2 ph/t (load_unload_h 0)."""
    l3 = p["add4"]["load_per_tonne"]
    lu, rate = (0.0, 1.2) if l3 else (0.25, 0.0)
    tr, st = p["transport"], p["stone"]
    m = np.random.default_rng(0).lognormal(math.log(st["block_median_kg"]), st["block_sigma"], 200_000)
    m = np.clip(m, st["block_min_kg"], st["block_max_kg"])
    mf = st["density_kg_m3"].get(cls, 2386.0) / 2386.0
    trips_crew = tonnes * 1000.0 / m.mean() * np.ceil(m * mf / pull).mean()
    trip = max(C, 15.0) / 0.27 / 3600 + max(L, 15.0) / 1.39 / 3600 + lu
    return trips_crew * trip + rate * tonnes * mf


def test_flag_off_is_the_old_threshold_rule_exactly(tmp_path, sites):
    s, p = spec(tmp_path, sites, name="off", flag=False)
    assert p["add4"]["rails_cost_choice"] is False                # default OFF
    t38, _ = haul.table_rows("mu0.38")
    t01, _ = haul.table_rows("mu0.1")
    t38, t01 = t38.reindex(s.index), t01.reindex(s.index)
    long_ = (t38["L"] > 1000).to_numpy()
    assert long_.sum() == 786
    assert np.array_equal((s["mu"] == 0.1).to_numpy(), long_)
    assert np.array_equal(s["C"].to_numpy(), np.where(long_, t01["C"], t38["C"]).astype(float))
    assert (s["lay_mh"] == 0).all()
    # the layer's rail_lay_mh_per_m has no effect while the flag is off
    s2, _ = spec(tmp_path, sites, {"transport.rail_lay_mh_per_m": 0.0}, name="off2", flag=False)
    pd.testing.assert_frame_equal(s, s2)


def test_parameters_from_the_addendum(tmp_path):
    p, _ = resolve(tmp_path, {"daybased.lit_rules": "realistic", **ON}, name="x")
    assert p["add4"]["rails_cost_choice"] is True
    assert p["transport"]["rail_lay_mh_per_m"] == 2.0
    assert p["transport"]["long_min_haul_m"] == 1000          # kept: realistic_oxen threshold
    assert p["addenda"]["ADD-4"]["transport.rail_lay_mh_per_m"] == 2.0


def test_short_route_site_takes_rails_when_cheaper(tmp_path, sites):
    s, p = spec(tmp_path, sites)
    t38, _ = haul.table_rows("mu0.38")
    t01, _ = haul.table_rows("mu0.1")
    a, r = t38.loc[DRY_TO_RAILS], t01.loc[DRY_TO_RAILS]
    assert a["L"] < 1000                                       # the old rule: dry ground
    T = int(sites.set_index("UID").at[DRY_TO_RAILS, "TWR_N"])
    dry = hand_mh(p, 1350.0 * T, a["C"], a["L"], a["cls"], 30 / 0.38)
    lay = 2.0 * max(r["L"], 15.0)
    rails = hand_mh(p, 1350.0 * T, r["C"], r["L"], r["cls"], 300.0) + lay
    assert rails < dry
    assert s.at[DRY_TO_RAILS, "mu"] == 0.1 and s.at[DRY_TO_RAILS, "pull"] == pytest.approx(300.0)
    assert s.at[DRY_TO_RAILS, "C"] == r["C"] and s.at[DRY_TO_RAILS, "lay_mh"] == pytest.approx(lay)


@pytest.mark.parametrize("l3", [False])  # D066: L3 inert in engine B (the True case is unreachable)
def test_choice_matches_the_hand_cost_on_a_sample(tmp_path, sites, l3):
    s, p = spec(tmp_path, sites, {"add4.load_per_tonne": l3}, name=f"l3{l3}")
    t38, _ = haul.table_rows("mu0.38")
    t01, _ = haul.table_rows("mu0.1")
    tw = sites.set_index("UID")["TWR_N"]
    dry_sites = list(s.index[s["mu"] == 0.38])
    assert len(dry_sites) < 200 and (len(dry_sites) > 0) == l3   # rails cheaper almost everywhere (L3 off: all)
    sample = dry_sites[:5] + list(s.index[(s["mu"] == 0.1)][::1500])
    for u in sample:
        a, r = t38.loc[u], t01.loc[u]
        lay = 2.0 * max(r["L"], 15.0)
        want_rails = (hand_mh(p, 1350.0 * tw[u], r["C"], r["L"], r["cls"], 300.0) + lay
                      < hand_mh(p, 1350.0 * tw[u], a["C"], a["L"], a["cls"], 30 / 0.38))
        assert (s.at[u, "mu"] == 0.1) == want_rails, u
        assert s.at[u, "lay_mh"] == pytest.approx(lay if want_rails else 0.0), u


def test_no_distance_threshold(tmp_path, sites):
    """With a prohibitive laying cost no site takes rails, however long its route (old rule: 786 sites > 1 km)."""
    s, _ = spec(tmp_path, sites, {"transport.rail_lay_mh_per_m": 1e9}, name="dear")
    assert (s["mu"] == 0.38).all() and (s["lay_mh"] == 0).all()
    s0, _ = spec(tmp_path, sites, {"transport.rail_lay_mh_per_m": 0.0}, name="free")
    t38, _ = haul.table_rows("mu0.38")
    short = (t38.reindex(s0.index)["L"] <= 1000).to_numpy()
    assert ((s0["mu"] == 0.1).to_numpy() & short).sum() > 6000


def test_realistic_oxen_keeps_the_threshold(tmp_path, sites):
    s, _ = spec(tmp_path, sites, {"daybased.lit_rules": "realistic_oxen"}, name="ox")   # flag ON
    t38, _ = haul.table_rows("mu0.38")
    assert np.array_equal(s["oxen"].to_numpy(), (t38.reindex(s.index)["L"] > 1000).to_numpy())
    assert (s["lay_mh"] == 0).all()


def test_laying_is_booked_once_to_transport_and_takes_builder_time(tmp_path):
    from model_b.sim import IslandB
    p, _ = resolve(tmp_path, {"daybased.p_coop": 1}, name="k")
    out = []
    for lay in (0.0, 600.0):
        sp = synthetic_spec(1, trip=0.4, pool_q=500.0)
        sp["lay_mh"] = lay
        r = IslandB(p, sp, synthetic_sites(1, towers=2), 7).run().runs[0]
        out.append(r)
    a, b = out
    assert b.mh_tr - a.mh_tr == pytest.approx(600.0)            # once per site, to transport
    assert b.t_fin - a.t_fin == pytest.approx(600.0 / b.B)      # every builder lays before the first trip
    assert b.B == a.B and b.pool == a.pool
