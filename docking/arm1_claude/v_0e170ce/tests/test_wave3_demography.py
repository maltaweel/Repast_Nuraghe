"""Wave 3 (D049): demographic growth, SCENARIOS.md section 9: at season s (t = s - 1) target = N if t >= T, else
min(N, floor(N exp(r (t - T)) + 1e-9)); sites start in the order default_rng([seed, 99991]).permutation(N)."""
import math

import numpy as np
import pytest

from test_wave3_helpers import run, w3_model

from model import wave3 as mw3

DEMOG = {"time.phase_frac": None, "time.start_rate_used": False, "work_party.population_ceiling": None}


def test_target_formula():
    n = 7167
    assert mw3.demog_target(n, 0.0035, 550, 550) == n and mw3.demog_target(n, 0.0035, 550, 900) == n
    assert mw3.demog_target(n, 0.0035, 550, 0) == math.floor(n * math.exp(-0.0035 * 550) + 1e-9) == 1045
    assert mw3.demog_target(n, 0.0042, 400, 399) == math.floor(n * math.exp(-0.0042)) == 7136
    t = [mw3.demog_target(n, 0.0035, 550, s) for s in range(0, 551)]
    assert all(b >= a for a, b in zip(t, t[1:]))


def test_model_starts_follow_the_target_and_the_run_stream(fixture_cfg):
    r, T = 0.08, 30
    m, p, d, sites = w3_model(fixture_cfg, dict(DEMOG, **{"switch.demog": {"r": r, "span_seasons": T}}), seed=5)
    n = m.n
    order = np.random.default_rng([5, 99991]).permutation(n)
    assert np.array_equal(m.start_order, order)
    rows = run(m)[0]
    start = np.array([x["start_season"] for x in sorted(rows, key=lambda x: x["idx"])])
    assert m.finished and (start >= 0).all()
    for s in range(0, T + 2):
        assert int((start <= s).sum()) == mw3.demog_target(n, r, T, s)
    # sites start in permutation order: start seasons are non-decreasing along the order
    assert all(start[order[k]] <= start[order[k + 1]] for k in range(n - 1))


def test_demog_needs_the_unphased_start(fixture_cfg):
    with pytest.raises(ValueError):
        w3_model(fixture_cfg, {"switch.demog": {"r": 0.01, "span_seasons": 10}})
