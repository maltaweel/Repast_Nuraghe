"""OP085 O27 (SCENARIOS.md 13: repair = repair_frac x (mean CHARGED MH per finished tower) x n): the base counts every
MH charged to the site for the tower, helper walks included."""
from test_wave3_helpers import run, w3_model

from model import wave3 as mw3

MT = {"p_collapse": 0.0, "repair_frac": 0.5, "occupation_years": 450}


def test_charged_mh_per_tower_includes_walks(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT}, seed=4)
    res = run(m)
    rows = {r["idx"]: r for r in res[0]}
    for i, a in m.agents.items():
        tm = mw3.tower_charged_list(a)
        assert len(tm) == a.towers
        assert abs(sum(tm) - rows[i]["mh_total"]) <= 1e-6 * max(1.0, rows[i]["mh_total"])  # all of it, walks too
    assert any(rows[i]["mh_helper_walk"] > 0 for i in rows)
