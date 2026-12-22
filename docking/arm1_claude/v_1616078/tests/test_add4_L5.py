"""ADD-4 L5 (redefined 5 Nov 15:51, D062): every run also reports island_years_p95 = the island-wide 95th percentile
of the site finish (seasons from season 0), next to the existing island years (calendar_years_to_finish_all,
unchanged); it never exceeds the calendar span."""
import json

import numpy as np
from audit_helpers import model

from model import outputs


def test_island_years_p95(fixture_cfg, tmp_path):
    m = model(fixture_cfg)
    m.run()
    res = m.gather_results()
    outputs.write_seed(tmp_path, 1, "sig", m, res, m.n, {"scenario": "t"})
    isl = json.loads((tmp_path / "seed_001/island.json").read_text())
    s22 = json.loads((tmp_path / "seed_001/island_s22.json").read_text())
    assert isl["calendar_years_to_finish_all"] == s22["island_time"]  # the existing measure, unchanged
    site = __import__("pandas").read_csv(tmp_path / "seed_001/sites_s22.csv")
    sd = m.p["time"]["season_days"]
    fin = [(r.finish_day + 1) / sd for r in site.itertuples()]
    assert abs(isl["island_years_p95"] - float(np.percentile(fin, 95))) < 1e-9
    assert 0 < isl["island_years_p95"] <= max(fin) + 1e-9  # never above the latest finish (calendar span)
    assert len({r["cohort"] for r in res[0]}) > 1  # the fixture is phased: the old per-cohort sum would differ
