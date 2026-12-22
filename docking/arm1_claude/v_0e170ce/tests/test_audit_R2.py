"""OP085 R2 (SCENARIOS.md 22: island time = (max finish_day + 1)/90 phased): island.json calendar_years_to_finish_all
is that island time, not the integer season count."""
import json

from audit_helpers import model

from model import outputs


def test_island_years(fixture_cfg, tmp_path):
    m = model(fixture_cfg)
    m.run()
    res = m.gather_results()
    outputs.write_seed(tmp_path, 1, "sig", m, res, m.n, {"scenario": "t"})
    isl = json.loads((tmp_path / "seed_001/island.json").read_text())
    s22 = json.loads((tmp_path / "seed_001/island_s22.json").read_text())
    assert isl["calendar_years_to_finish_all"] == s22["island_time"]
    assert isl["seasons_to_finish_all"] == m.season and isinstance(isl["calendar_years_to_finish_all"], float)
