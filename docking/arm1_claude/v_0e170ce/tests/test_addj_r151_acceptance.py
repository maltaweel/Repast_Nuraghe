"""Addendum 2026-11-07j acceptance: the R151 mutual-help deadlock (DECISION_LOG D080-D081).

Two allied sites (mutual trust 1.0 >= alliance_threshold), feast attraction on (11.2, beta4 2.0, surplus_t 30 t: the
logit gains 60, acceptance ~ 1), join mode, both always asking (req = 1), small parties (residents 5-10, B = 3).
On the pre-addendum code (8bd3a44) each accepted request reserved the helper's days; from season 6 both owners had
reserved 90 of 90 days and 0 own days, every season, and the run reached max_seasons (1000) with 0 towers built
(measured: finished False, season 1000, mh_own [5497, 15120] frozen). Under addendum j accepting reserves nothing and
help parts are worked on the helper's own pool: the pair finishes."""
import numpy as np
import pytest

from fixtures import make_fixture
from test_wave3_helpers import FOOD_CENTRAL, w3_model


def pair(tmp_path, max_seasons, seed=2, fx_seed=2):
    cfg = make_fixture(tmp_path, n_sites=2, seed=fx_seed, extent_m=1500.0, with_sea=False)
    ov = {"switch.feast_attract": dict(FOOD_CENTRAL, beta4=2.0), "time.phase_frac": 1,
          "time.max_seasons": max_seasons, "cooperation.help_mode": "join", "cooperation.epsilon": 0.0,
          "work_party.residents_by_towers": [[5, 10]] * 7}

    def prep(st, sites, faces):
        st.surplus_t = np.full(len(sites), 30.0)

    m, p, d, sites = w3_model(cfg, ov, seed=seed, prep=prep)
    a, b = m.agents[0], m.agents[1]
    a.trust[1] = b.trust[0] = 1.0
    for x in (a, b):  # both always ask on quarry, dress and build (as the R151 pair did)
        def act(season, f=x.activate, x=x):
            f(season)
            for k in ("req_quarry", "req_dress", "req_build"):
                x.qd[k][0] = -1e9
        x.activate = act
    return m


def test_r151_pair_finishes(tmp_path):
    m = pair(tmp_path, 1000)
    a, b = m.agents[0], m.agents[1]
    assert (a.builders, b.builders) == (3, 3) and a.neighbours and b.neighbours
    m.run()
    m.gather_results()
    assert m.finished and m.season < 100
    assert [x.tower for x in (a, b)] == [x.towers for x in (a, b)]
    assert a.trust[1] >= m.p["cooperation"]["alliance_threshold"] and b.trust[0] >= 0.7  # still allied
    assert a.n_help_recv > 0 and b.n_help_recv > 0  # they did help each other
    assert sum(r for r in (a.mh_helpers, b.mh_helpers)) == pytest.approx(
        sum(sum(x.mh_given.values()) for x in (a, b)))


def test_r151_pair_cut_by_max_seasons_is_an_error(tmp_path):
    m = pair(tmp_path, 10)
    with pytest.raises(RuntimeError, match="max_seasons"):
        m.run()
