"""Wave 3 (D049): collapse and repair, SCENARIOS.md section 13: n ~ Binomial(towers finished so far, p_collapse) per
site each season from default_rng([seed, 1401]) (sites in index order); a repair task of repair_frac x mean charged MH
per finished tower x n, owner only, recorded in mh_repair (not mh_total); post-hoc expected repair."""
import math

import numpy as np
import pandas as pd

from test_wave3_helpers import run, w3_model

from model import outputs
from model import wave3 as mw3

MT = {"p_collapse": 0.02, "repair_frac": 0.5, "occupation_years": 450}


def test_draws_follow_the_island_stream(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT}, seed=4)
    ref = np.random.default_rng([4, 1401])
    for a in m.agents.values():  # pretend some towers are finished, with known charged MH (O27: per tower index)
        a.w3.tower_mh = list(range(a.idx % 3))
        a.w3.tcharged = {k: 1000.0 * (k + 1) for k in range(a.idx % 3)}
    fin = np.array([len(m.agents[i].w3.tower_mh) for i in range(m.n)])
    for _season in range(30):
        before = {i: a.w3.repair_h for i, a in m.agents.items()}
        mw3.maintenance_draws(m)
        k = ref.binomial(fin, 0.02)
        for i, a in m.agents.items():
            tm = mw3.tower_charged_list(a)
            want = 0.5 * (sum(tm) / len(tm)) * k[i] if k[i] else 0.0
            assert math.isclose(a.w3.repair_h - before[i], want)


def test_repairs_are_outside_mh_total(fixture_cfg, tmp_path):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT}, seed=1)
    res = run(m)
    rows = res[0]
    assert m.finished and sum(r["mh_repair"] for r in rows) > 0
    for r in rows:
        assert math.isclose(r["mh_total"], sum(r[f"mh_{x}"] for x in m.labels))
        assert math.isclose(r["mh_total"], r["mh_own"] + r["mh_by_helpers"], rel_tol=1e-9)
    outputs.write_seed(tmp_path, 1, "sig", m, res, m.n, {"scenario": "t"})
    s = pd.read_csv(tmp_path / "seed_001/sites_s22.csv")
    assert {"mh_repair", "repair_expected_mh", "occupation_remaining_years"} <= set(s.columns)
    end = s["finish_day"].max()
    rem = np.maximum(0.0, 450 - (end - s["finish_day"] + 1) / 90.0)
    tmh = np.array([sum(mw3.tower_charged_list(m.agents[i])) for i in range(m.n)])
    assert np.allclose(s["repair_expected_mh"], 0.02 * 0.5 * tmh * rem)
    assert np.allclose(s["mh_repair"], [r["mh_repair"] for r in rows])
