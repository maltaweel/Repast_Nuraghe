"""OP085 B7 (D056):
(1) the ramp earth density is the section-2 key `ramp.earth_density_kg_m3` (SCENARIOS.md SC:72 "Earth density of the
    ramp rule (section 14.3; default 1600)"; 19.5 SC:850 "at the earth cost of 14.3"; SC:525 the 14.3 formula), so a
    row can set it and the default stays 1600;
(2) crews on sea sites pull at the scenario's mu (19.6 SC:857 "Pull: transport.pull_kg_per_person (100) when the
    scenario's mu is 0.3, else f_person_kgf/mu"; 19.6 SC:886 takes only the sea TRIP from section 6)."""
import numpy as np
import pandas as pd
import pytest

from engineb_helpers import ROOT, resolve
from model_b import haul

SEA = "data/inputs/sea_sets_v15b/headline/sites_haul_sea5kn.csv"


@pytest.fixture(scope="module")
def sites():
    from model_b.run import load_sites
    return load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}}).iloc[:300].reset_index(drop=True)


def earth_ph_m3(rho):
    return (4.2 + rho / 1000.0 + rho / 50.0 * 50.0 * 0.000444) * 2.0   # SC:525


@pytest.mark.parametrize("rho", [None, 1500, 1700])
def test_ramp_density_is_the_section2_key(tmp_path, sites, rho):
    ov = {"daybased.lit.lift": "ramp"}
    if rho is not None:
        ov["ramp.earth_density_kg_m3"] = rho
    p, _ = resolve(tmp_path, ov, family="daybased_literature", name=f"r{rho}")
    assert p["ramp"]["earth_density_kg_m3"] == (1600 if rho is None else rho)
    s = haul.site_specs(p, sites)[0]
    V = 0.5 * (14.0 / 0.2) * 14.0 * 3.0
    want = V * earth_ph_m3(1600.0 if rho is None else rho) * sites["TWR_N"].to_numpy()
    assert np.allclose(s["lift_fixed"].to_numpy(), want)


def test_bad_ramp_density_rejected(tmp_path):
    with pytest.raises(ValueError):
        resolve(tmp_path, {"ramp.earth_density_kg_m3": -5}, name="bad")


def test_sea_pull_follows_the_scenario_mu(tmp_path):
    from model_b.run import load_sites
    allsites = load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})
    ref = pd.read_csv(ROOT / SEA).set_index("UID").reindex(allsites["UID"])
    m = (ref["mode"] == "sea").to_numpy()
    p, _ = resolve(tmp_path, {"sea.sea_kn": 5, "daybased.lit.mu": 0.1, "daybased.lit.haul": "mu0.1"},
                   family="daybased_literature", name="sea01", sea_tables=SEA)
    s = haul.site_specs(p, allsites, ROOT / SEA)[0]
    assert m.sum() == 52 and s["sea"].to_numpy().sum() == 52
    assert np.allclose(s["pull"].to_numpy(), 30.0 / 0.1)               # 300 kg/person at sea sites too
    assert np.allclose(s["trip"].to_numpy()[m], ref["sea_trip_h"].to_numpy()[m])
    p3, _ = resolve(tmp_path, {"sea.sea_kn": 5}, family="daybased_literature", name="sea03", sea_tables=SEA)
    assert (haul.site_specs(p3, allsites, ROOT / SEA)[0]["pull"] == 100).all()   # mu 0.3: unchanged
