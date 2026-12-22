"""OP085 O30 (SCENARIOS.md 10.1: the additions are built by max(1, floor(f B + 0.5)), 'which replaces B when the
addition unit starts'): also when the keep and the additions merged into one slice."""
import math

from test_wave3_helpers import run, w3_model


def test_merged_staged_site_uses_the_addition_crew(fixture_cfg):
    ov = {"switch.phase_order": {"rule": "staged", "staged_share": 1.0, "addition_crew_factor": 0.5}}
    m, p, d, sites = w3_model(fixture_cfg, ov, seed=2)
    b0 = {i: a.builders for i, a in m.agents.items()}
    merged = [i for k, lst in enumerate(m.units) for i, hi in lst if hi is None and m.staged[i]]
    assert merged, "fixture should have a staged site whose keep and additions share a slice"
    rows = {r["idx"]: r for r in run(m)[0]}
    for i in merged:
        assert m.agents[i].builders == max(1, math.floor(0.5 * b0[i] + 0.5))
        assert rows[i]["builders"] == b0[i]  # R4: the reported party is the drawn one
