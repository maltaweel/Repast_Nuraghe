"""Wave 3 (D049): section-22 switch columns (mh_found, mh_fillcarry, mh_lintel, mh_repair, mh_levy, mh_master, ...):
in sites_s22.csv the stage columns include their switch breakouts, so they still add up to mh_total."""
import numpy as np
import pandas as pd

from test_wave3_helpers import run, w3_model

from model import outputs


def test_switch_columns(fixture_cfg, tmp_path):
    ov = {"switch.found": {"depth_m": 1.0}, "switch.fill": {"f": 0.3},
          "switch.lintel": {"kg": 3000, "max_asks": 10, "fallback_seasons": 5}}
    m, p, d, _ = w3_model(fixture_cfg, ov, seed=1)
    res = run(m)
    outputs.write_seed(tmp_path, 1, "sig", m, res, m.n, {"scenario": "t"})
    s = pd.read_csv(tmp_path / "seed_001/sites_s22.csv")
    old = pd.read_csv(tmp_path / "seed_001/sites.csv")
    for c in ("mh_found", "mh_fillcarry", "mh_lintel"):
        assert c in s and c in old and np.allclose(s[c], old[c])
    assert (s["mh_found"] > 0).all() and (s["mh_fillcarry"] > 0).any() and (s["mh_lintel"] > 0).any()
    parts = ["mh_quarry", "mh_dress", "mh_transport", "mh_build", "mh_lift", "mh_setup", "mh_track",
             "mh_walk"]
    assert np.allclose(s[parts].sum(axis=1), s["mh_total"])
    assert np.allclose(s["mh_quarry"], old["mh_quarry"] + old["mh_split"] + old["mh_found"])  # R1: splits in quarry
    assert np.allclose(s["mh_transport"], old["mh_transport"] + old["mh_fillcarry"] + old["mh_lintel"])
    assert np.allclose(old[[f"mh_{x}" for x in m.labels]].sum(axis=1), old["mh_total"])
    isl = __import__("json").loads((tmp_path / "seed_001/island_s22.json").read_text())
    assert np.isclose(isl["wave3"]["island_mh_found"], s["mh_found"].sum())
