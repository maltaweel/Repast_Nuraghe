"""Phasing in 10% cohorts: permutation from default_rng([seed, 4242]), season-start rule."""
import numpy as np

from model import mechanisms as mech


def test_cohort_membership(pd_):
    p, _ = pd_
    n = 37
    coh = mech.cohorts(5, p, n)
    order = np.random.default_rng([5, 4242]).permutation(n)
    for k in range(10):
        assert set(np.nonzero(coh == k)[0]) == set(order[(k * n) // 10:((k + 1) * n) // 10])


def test_season_start_rule(fixture_cfg):
    from conftest import build_model
    m = build_model(fixture_cfg, seed=3)
    m.run()
    starts, fins = {}, {}
    for a in m.agents.values():
        starts.setdefault(a.cohort, set()).add(a.start_season)
        fins.setdefault(a.cohort, []).append(a.finish_season)
    assert all(len(s) == 1 for s in starts.values())
    ks = sorted(starts)
    assert starts[ks[0]] == {0}
    for k0, k1 in zip(ks, ks[1:]):
        assert next(iter(starts[k1])) == max(fins[k0]) + 1
    assert m.season == max(max(f) for f in fins.values()) + 1
