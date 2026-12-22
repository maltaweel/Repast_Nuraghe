"""Engine B 19.5 stage labour (pool target): Webster default and the literature terms."""
import math

import numpy as np
import pandas as pd
import pytest

from engineb_helpers import resolve
from model_b import haul

LEVER_PP = 2.178959350123636     # parameters_headline.yaml derived.lift_ph_per_piece_lever
STAIR_PP = 0.3702707374004564    # derived.lift_ph_per_piece_stair
FACADE = 18975.187783537553      # derived.facade_extra_ph_per_tower
EARTH = (4.2 + 1.6 + 1600 / 50 * 50 * 0.000444) * 2
RAMP = 0.5 * (14 / 0.2) * 14 * 3.0 * EARTH


def terms(tmp_path, ov, towers=(1, 2, 3, 4, 5, 7), types=None, on=None, hard=None, name="t"):
    p, _ = resolve(tmp_path, ov, family="daybased_literature", name=name)
    n = len(towers)
    sites = pd.DataFrame({"TWR_N": list(towers), "TYPE": types or ["Nuraghe (generico)"] * n})
    spec = pd.DataFrame({"on_outcrop": on or [False] * n, "hard": hard or [1.0] * n})
    return haul.stage_terms(p, sites, spec, p["daybased"]["lit_rules"]), p


def test_default_webster_pool(tmp_path):
    t, _ = terms(tmp_path, {})
    T = np.array([1, 2, 3, 4, 5, 7])
    total = t["q"] + t["dr"] + t["build"] + t["lift_fixed"]
    assert np.allclose(total, (500 * 5 + 1300 * 8 + 700 * 8) * T) and (t["lift_pp"] == 0).all()
    assert np.allclose(t["target_t"], 1350 * T)


def test_classes(tmp_path):
    t, _ = terms(tmp_path, {"daybased.lit.classes": True}, towers=(1, 2, 3, 4, 7))
    assert list(t["target_t"]) == [1350, 3100, 3100, 6700, 6700]
    assert np.allclose(t["q"], [2500, 6000, 6000, 12500, 12500])
    assert np.allclose(t["dr"], [10400, 24000, 24000, 51200, 51200])
    assert np.allclose(t["build"] + t["lift_fixed"], [5600, 12800, 12800, 28000, 28000])


@pytest.mark.parametrize("rule,rate", [("scree", 2.0), ("joints_low", 11.1), ("joints_high", 17.5)])
def test_quarry_rates(tmp_path, rule, rate):
    t, _ = terms(tmp_path, {"daybased.lit.quarry": rule}, towers=(1, 3), name=rule)
    assert np.allclose(t["q"], [rate * 1350 * 1000 / 2386 * T for T in (1, 3)])


def test_dress(tmp_path):
    t, _ = terms(tmp_path, {"daybased.lit.dress": None}, towers=(1, 3), name="none")  # runlist parses none as null
    assert (t["dr"] == 0).all()
    t, _ = terms(tmp_path, {"daybased.lit.dress": "fine"}, towers=(1, 2, 3), name="fine")
    assert np.allclose(t["dr"], [10400, 2 * (10400 + FACADE), 3 * (10400 + FACADE)])


def test_density_hardness(tmp_path):
    t, _ = terms(tmp_path, {"daybased.lit.density": True}, towers=(2, 2), hard=[2.0, 1.0])
    assert np.allclose(t["q"], [2 * 5000, 5000]) and np.allclose(t["dr"], [2 * 20800, 20800])
    assert np.allclose(t["build"], [5600, 5600])


def test_lift_rules(tmp_path):
    t, _ = terms(tmp_path, {"daybased.lit.lift": "lever"}, towers=(2,), name="lever")
    assert t["lift_fixed"][0] == 0 and abs(t["lift_pp"][0] - LEVER_PP) < 1e-12 and t["build"][0] == 5600
    t, _ = terms(tmp_path, {"daybased.lit.lift": "stair"}, towers=(2,), name="stair")
    assert abs(t["lift_pp"][0] - STAIR_PP) < 1e-12
    t, _ = terms(tmp_path, {"daybased.lit.lift": "ramp"}, towers=(1, 3), name="ramp")
    assert np.allclose(t["lift_fixed"], [RAMP, 3 * RAMP]) and abs(RAMP - 19140.576) < 1e-3


def test_learning(tmp_path):
    t, _ = terms(tmp_path, {"daybased.lit.learning": True}, towers=(1, 3))
    f3 = (1 + 0.85 + 0.85 ** 2) / 3
    assert np.allclose(t["q"], [2500, 7500 * f3]) and np.allclose(t["build"], [2800, 8400 * f3])
    assert np.allclose(t["lift_fixed"], [2800, 8400])  # addendum k (SP-22, OP273): lift never discounted


def test_realistic_rules(tmp_path):
    proto = "Nuraghe a corridoio (protonuraghe)"
    t, _ = terms(tmp_path, {"daybased.lit_rules": "realistic"}, towers=(1, 2, 3, 1),
                 types=[proto, "Nuraghe (generico)", "Nuraghe complesso", "Nuraghe (generico)"],
                 on=[True, False, True, False], hard=[1.0, 2.0, 1.0, 1.0])
    v = 1350 * 1000 / 2386
    f2, f3 = (1 + 0.85) / 2, (1 + 0.85 + 0.85 ** 2) / 3
    assert np.allclose(t["q"], [11.1 * v, 2.0 * 2 * v * 2 * f2, 11.1 * 3 * v * f3, 2.0 * v])
    assert np.allclose(t["dr"], [0, 20800 * 2 * f2, 3 * (10400 + FACADE) * f3, 0])
    assert np.allclose(t["lift_pp"], [LEVER_PP, STAIR_PP, STAIR_PP, STAIR_PP])  # addendum k: lift not discounted


def test_pool_in_site_run_adds_pieces_splits_hoist(tmp_path):
    """mh_other = q + dr + build + lift (+ n_pieces x per-piece lift) + cuts + hoist."""
    from engineb_helpers import synthetic_sites, synthetic_spec
    from model_b.sim import IslandB
    p, _ = resolve(tmp_path, {"daybased.p_coop": 0}, name="pc0")
    spec = synthetic_spec(1, pool_q=1000.0)
    spec["lift_pp"] = 0.5
    spec["hoist_m"] = 3.0
    r = IslandB(p, spec, synthetic_sites(1), 4).run().runs[0]
    hoist = 0.37 / 0.9 * 3.0 * r.n_pieces
    assert r.n_pieces == r.n_blocks + r.n_splits
    assert math.isclose(r.pool, 1000 + 0.5 * r.n_pieces + r.n_splits + hoist)
