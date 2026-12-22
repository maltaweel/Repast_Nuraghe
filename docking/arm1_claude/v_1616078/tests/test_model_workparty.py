"""Work parties: residents by towers, adult share, builders rounding, population ceiling + redraw."""
import copy
import math

import numpy as np
import pytest

from model import mechanisms as mech


def test_residents_range_by_towers(pd_):
    p, _ = pd_
    tab = p["work_party"]["residents_by_towers"]
    for t in range(1, 8):
        lo, hi = mech.residents_range(p, t)
        assert (lo, hi) == tuple(map(float, tab[t - 1]))
        rng = np.random.default_rng(5)
        xs = [mech.draw_residents(rng, p, t) for _ in range(200)]
        assert min(xs) >= lo and max(xs) <= hi


def test_residents_first_draw_of_site_stream(pd_):
    p, _ = pd_
    r = mech.draw_residents(mech.site_stream(p, 3, 9067800), p, 2)
    lo, hi = mech.residents_range(p, 2)
    assert r == np.random.default_rng([3, 9067800]).uniform(lo, hi)


@pytest.mark.parametrize("res,exp", [(0.0, 1), (1.24, 1), (5.0, 2), (6.25, 3), (3.74, 1), (3.75, 2), (100.0, 40)])
def test_builders_rounding(pd_, res, exp):
    p, _ = pd_
    assert mech.builders_from_residents(p, res) == max(1, math.floor(p["work_party"]["adult_share"] * res + 0.5))
    assert mech.builders_from_residents(p, res) == exp


def test_ceiling_not_binding(pd_):
    p, _ = pd_
    res, k, sc = mech.apply_population_ceiling(p, 1, [1, 2], [30.0, 50.0])
    assert res == [30.0, 50.0] and k == 0 and not sc


def test_ceiling_redraw_and_scale(pd_):
    p, _ = pd_
    q = copy.deepcopy(p)
    towers = [1] * 10
    q["work_party"]["population_ceiling"] = 400.0  # 10 x U[5,40] has mean 225 -> first redraw fits
    res, k, sc = mech.apply_population_ceiling(q, 7, towers, [40.0] * 10 + [0.0] * 0 + [])  # 400 <= 400
    assert k == 0
    res, k, sc = mech.apply_population_ceiling(q, 7, towers, [41.0] * 10)
    assert k >= 1 and not sc and sum(res) <= 400.0
    rng = np.random.default_rng([7, 31337, k])
    assert res == [mech.draw_residents(rng, q, t) for t in towers]
    q["work_party"]["population_ceiling"] = 10.0  # impossible: scale the k=100 draw
    res, k, sc = mech.apply_population_ceiling(q, 7, towers, [41.0] * 10)
    assert sc and k == 100 and sum(res) == pytest.approx(10.0)


def test_model_applies_ceiling(fixture_cfg):
    from conftest import build_model
    m = build_model(fixture_cfg, seed=2, overrides={"work_party.population_ceiling": 150.0})
    for k, mem in enumerate(m.cohort_members):
        assert m.residents[mem].sum() <= 150.0 + 1e-9
    assert any(c[1] for c in m.ceiling_info)
