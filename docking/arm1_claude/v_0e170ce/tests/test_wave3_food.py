"""Wave 3 (D049): food, SCENARIOS.md section 11: production per site, the food cap on the work party and on the
hands a helper can add (11.1), and the feast term beta4 surplus_t of the asker in the acceptance logit (11.2)."""
import math

import numpy as np
import pandas as pd

from test_wave3_helpers import FOOD_CENTRAL, activate, w3_model

from conftest import ROOT
from model import wave3 as mw3


def test_production_and_cap_from_the_catchment_table():
    df = pd.read_csv(ROOT / "data/inputs/extra/site_food_r1500.csv")
    r = df.iloc[0].to_dict()
    f = dict(FOOD_CENTRAL, min_hands=1)
    ar = sum(r[f"ha_{c}"] for c in ("I", "II", "III", "IV")) + 0.274 * r["ha_urban"]
    past = sum(r[f"ha_{c}"] for c in ("V", "VI", "VII", "VIII")) + (1 - 0.274) * r["ha_urban"]
    P = ar * 0.5 * 440 + past * 15
    assert math.isclose(mw3.food_production(r, f), P)
    assert mw3.food_cap(P, f, 90) == max(1, math.floor(0.2 * P / 90))
    assert mw3.food_cap(0.0, f, 90) == 1


def test_food_cap_limits_builders_and_helper_hands(fixture_cfg):
    caps = {}

    def prep(st, sites, faces):
        st.food_cap = np.array([1 + (i % 4) * 3 for i in range(len(sites))])
        caps["c"] = st.food_cap

    m, p, d, sites = w3_model(fixture_cfg, {"switch.food_cap": dict(FOOD_CENTRAL, min_hands=1)}, seed=1, prep=prep)
    from conftest import build_model
    h = build_model(fixture_cfg, seed=1)
    for i, a in m.agents.items():
        assert a.builders == max(1, min(h.agents[i].builders, int(caps["c"][i])))
    # a helper adds at most cap - B_owner hands
    a, snap = activate(m, lambda a: a.food_hands_cap is not None and a.food_hands_cap > a.builders)
    for j in [j for (j, _dk, _th) in a.neighbours]:
        m.agents[j].activate(0)
    snap = m.snapshot()
    a.plan_requests(snap)
    for si, st in enumerate(a.req_states):
        while a.next_ask(si, snap) is not None:
            assert st.cur[1] <= a.food_hands_cap - a.builders


def test_feast_term_in_the_acceptance_logit(fixture_cfg):
    beta4 = 0.5
    ov = {"switch.feast_attract": dict(FOOD_CENTRAL, beta4=beta4)}

    def prep(st, sites, faces):
        st.surplus_t = np.linspace(0.0, 12.0, len(sites))

    m, p, d, _ = w3_model(fixture_cfg, ov, seed=1, prep=prep)
    i, j = sorted(m.agents)[:2]
    a, b = m.agents[i], m.agents[j]
    b.activate(0)
    snap_b = b.snapshot()
    st = np.random.default_rng(123)
    for owner in sorted(m.agents)[:10]:
        b.rng = np.random.default_rng(st.integers(1 << 30))
        state = b.rng.bit_generator.state
        acc, busy = b.consider(owner, 3.0, snap_b, 0)
        b.rng.bit_generator.state = state
        c = p["cooperation"]
        z = c["beta0"] + c["beta1"] * c["trust0"] - c["beta2"] * snap_b[5] - c["beta3"] * 3.0 \
            + beta4 * m.agents[owner].w3.surplus_t
        assert not busy and acc == (b.rng.random() < 1.0 / (1.0 + math.exp(-z)))
    # accept_fixed: no feast term (11.2: non-fixed requests only)
    p["cooperation"]["accept_fixed"] = 0.0
    assert b.consider(sorted(m.agents)[-1], 3.0, snap_b, 0) == (False, False)
    p["cooperation"]["accept_fixed"] = None
