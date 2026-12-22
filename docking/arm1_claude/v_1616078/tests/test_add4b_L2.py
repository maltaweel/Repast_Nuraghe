"""ADD-4 L2, engine B: "assume no loose stones". Under daybased.lit_rules (19.6, SC:881 "Quarry: joints_low if the
site is on its outcrop (from the chosen row), else scree") every site now quarries bedrock along joints
(joints_low, 11.1 ph/m3) x hardness; the on-outcrop flag no longer changes the technique. Rows that set the
quarry themselves (daybased.lit.quarry=scree: R058, R077) keep scree. Flag add4.bedrock_everywhere (default OFF =
the 19.6 rule exactly as before ADD-4)."""
import numpy as np
import pandas as pd
import pytest

from engineb_helpers import resolve
from model_b import haul

V = 1350 * 1000 / 2386


def terms(tmp_path, ov, on, name):
    p, _ = resolve(tmp_path, ov, family="daybased_literature", name=name)
    n = len(on)
    sites = pd.DataFrame({"TWR_N": [1] * n, "TYPE": ["Nuraghe (generico)"] * n})
    spec = pd.DataFrame({"on_outcrop": on, "hard": [1.0, 1.7][:n]})
    return haul.stage_terms(p, sites, spec, p["daybased"]["lit_rules"]), p


ON = {"add4.bedrock_everywhere": True}


@pytest.mark.parametrize("rules", ["realistic", "realistic_oxen"])
def test_flag_off_is_the_old_rule(tmp_path, rules):
    t, p = terms(tmp_path, {"daybased.lit_rules": rules}, [True, False], f"off{rules}")
    assert p["add4"]["bedrock_everywhere"] is False
    assert np.allclose(t["q"], [11.1 * V, 2.0 * V * 1.7])           # joints_low on the outcrop, else scree


@pytest.mark.skip(reason="D066: L2/L3 are inert in engine B (the lead, 5 Nov); the ON path is unreachable, see test_add4b_D066_inert.py")
def test_off_outcrop_sites_quarry_bedrock(tmp_path):
    t, p = terms(tmp_path, {"daybased.lit_rules": "realistic", **ON}, [True, False], "r")
    assert np.allclose(t["q"], [11.1 * V, 11.1 * V * 1.7])          # old: [11.1 V, 2.0 V x 1.7]


@pytest.mark.skip(reason="D066: L2/L3 are inert in engine B (the lead, 5 Nov); the ON path is unreachable, see test_add4b_D066_inert.py")
def test_realistic_oxen_too(tmp_path):
    t, _ = terms(tmp_path, {"daybased.lit_rules": "realistic_oxen", **ON}, [False], "ro")
    assert np.allclose(t["q"], [11.1 * V])


def test_rows_setting_scree_keep_it(tmp_path):
    t, _ = terms(tmp_path, {"daybased.lit.quarry": "scree", **ON}, [False, True], "sc")
    assert np.allclose(t["q"], [2.0 * V, 2.0 * V * 1.7])  # hard as given to stage_terms


@pytest.mark.skip(reason="D066: L2/L3 are inert in engine B (the lead, 5 Nov); the ON path is unreachable, see test_add4b_D066_inert.py")
def test_no_scree_in_clean_realistic_spec(tmp_path):
    from model_b.run import load_sites
    sites = load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})
    p, _ = resolve(tmp_path, {"daybased.lit_rules": "realistic", **ON}, family="daybased_literature", name="full")
    s = haul.site_specs(p, sites)[0]
    T = sites["TWR_N"].to_numpy()
    lf = np.array([np.mean(0.85 ** np.arange(t)) for t in T])
    assert (~s["on_outcrop"]).sum() > 1000
    assert np.allclose(s["q"], 11.1 * V * T * s["hard"] * lf)
