"""OP085 R5 (SCENARIOS.md 13: the repair task 'is recorded in mh_repair'): mh_repair records the MH of every repair
task assigned, also the part still pending at the island's end (the worked part is mh_repair_done)."""
import math

from test_wave3_helpers import w3_model

from model import wave3 as mw3

MT = {"p_collapse": 1.0, "repair_frac": 0.5, "occupation_years": 450}


def test_assigned_repair_recorded(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT}, seed=4)
    a = next(iter(m.agents.values()))
    a.w3.tower_mh = [0]
    a.w3.tcharged = {0: 1000.0}
    mw3.maintenance_draws(m)  # p_collapse 1: n = 1 for the one finished tower
    assert math.isclose(a.w3.mh_repair, 500.0) and a.w3.mh_repair_done == 0.0  # recorded before any work
    assert mw3.s22_columns(a)["mh_repair"] == 500.0
