"""OP085 R1 (PARAMETERS.md 97: split cuts are 'man-hours added to the quarry task'; SCENARIOS.md 22 columns):
sites_s22.csv mh_quarry includes the splits (no separate mh_split column)."""
import numpy as np
import pandas as pd
from audit_helpers import model

from model import outputs


def test_quarry_includes_splits(fixture_cfg, tmp_path):
    m = model(fixture_cfg)
    m.run()
    res = m.gather_results()
    outputs.write_seed(tmp_path, 1, "sig", m, res, m.n, {"scenario": "t"})
    s = pd.read_csv(tmp_path / "seed_001/sites_s22.csv")
    old = pd.read_csv(tmp_path / "seed_001/sites.csv")
    assert "mh_split" not in s and (old["mh_split"] > 0).any()
    assert np.allclose(s["mh_quarry"], old["mh_quarry"] + old["mh_split"])
    parts = ["mh_quarry", "mh_dress", "mh_transport", "mh_build", "mh_lift", "mh_setup", "mh_track", "mh_walk"]
    assert np.allclose(s[parts].sum(axis=1), s["mh_total"])
