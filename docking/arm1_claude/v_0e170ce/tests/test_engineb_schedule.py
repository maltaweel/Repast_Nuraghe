"""Engine B 19.1 schedule: day counting, hours_per_day, phased cohorts, safety stop."""
import math

import numpy as np

from engineb_helpers import resolve, synthetic_sites, synthetic_spec
from model_b.sim import IslandB


def test_days_from_working_hours(tmp_path):
    p, _ = resolve(tmp_path, {})
    isl = IslandB(p, synthetic_spec(3, trip=[0.5, 2.0, 7.0], pool_q=500.0), synthetic_sites(3), 1).run()
    for r in isl.runs:
        assert r.finished and r.start_day == 1
        assert isl.finish_day(r.t_fin) == math.ceil(r.t_fin / 8 - 1e-9)
    rows = isl.rows(False)
    assert [x["days"] for x in rows] == [math.ceil(r.t_fin / 8 - 1e-9) for r in isl.runs]


def test_hours_per_day_changes_only_days(tmp_path):
    out = {}
    for h in (6, 8, 10):
        p, _ = resolve(tmp_path, {"time.hours_per_day": h}, name=f"h{h}")
        isl = IslandB(p, synthetic_spec(2, trip=[1.3, 3.1], pool_q=900.0), synthetic_sites(2, towers=2), 9).run()
        out[h] = isl.rows(False)
    for a, b in zip(out[6], out[10]):
        assert a["elapsed_h"] == b["elapsed_h"] and a["mh_total"] == b["mh_total"]
        assert a["days"] == math.ceil(a["elapsed_h"] / 6 - 1e-9) and b["days"] == math.ceil(b["elapsed_h"] / 10 - 1e-9)


def test_phased_cohorts(tmp_path):
    N = 10
    p, _ = resolve(tmp_path, {"time.phase_frac": 0.2})
    isl = IslandB(p, synthetic_spec(N, trip=list(np.linspace(0.3, 3, N)), pool_q=300.0), synthetic_sites(N), 5).run()
    order = np.random.default_rng([5, 4242]).permutation(N)
    for j in range(5):
        members = order[(j * N) // 5:((j + 1) * N) // 5]
        assert set(np.flatnonzero(isl.cohort_of == j)) == set(members)
    starts = {}
    for i, r in enumerate(isl.runs):
        starts.setdefault(int(isl.cohort_of[i]), set()).add(r.start_day)
        assert r.t0 == (r.start_day - 1) * 8
    assert all(len(v) == 1 for v in starts.values()) and min(starts[0]) == 1
    for j in range(4):
        last = max(isl.finish_day(r.t_fin) for i, r in enumerate(isl.runs) if isl.cohort_of[i] == j)
        assert starts[j + 1] == {last + 1}
    rows = isl.rows(False)
    assert all("phase" in x and "start_day" in x for x in rows)


def test_safety_stop(tmp_path):
    p, _ = resolve(tmp_path, {})
    p["daybased"]["safety_days"] = 1
    isl = IslandB(p, synthetic_spec(1, trip=50.0), synthetic_sites(1), 1).run()
    assert not isl.runs[0].finished and not isl.finished_all
    assert math.isnan(isl.rows(False)[0]["days"])
