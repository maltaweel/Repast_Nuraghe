"""Addendum k (SP-22, OP273): lift is never discounted, engine B included. The learning factor (mean of 0.85^i,
i = 0 ... TWR_N - 1) applies to q, dr and build only; the Webster lift share, the ramp and the per-piece lever /
stair lift keep their undiscounted values (supersedes SC:851 "q, dr, build and lift x ...")."""
import numpy as np
import pandas as pd
import pytest

from engineb_helpers import resolve
from model_b import haul

LEVER_PP = 2.178959350123636     # parameters_headline.yaml derived.lift_ph_per_piece_lever
STAIR_PP = 0.3702707374004564    # derived.lift_ph_per_piece_stair
EARTH = (4.2 + 1.6 + 1600 / 50 * 50 * 0.000444) * 2
RAMP = 0.5 * (14 / 0.2) * 14 * 3.0 * EARTH
F = {T: float(np.mean(0.85 ** np.arange(T))) for T in (1, 2, 3, 5)}


def terms(tmp_path, ov, towers, types=None, on=None, name="t"):
    p, _ = resolve(tmp_path, ov, family="daybased_literature", name=name)
    n = len(towers)
    sites = pd.DataFrame({"TWR_N": list(towers), "TYPE": types or ["Nuraghe (generico)"] * n})
    spec = pd.DataFrame({"on_outcrop": on or [False] * n, "hard": [1.0] * n})
    return haul.stage_terms(p, sites, spec, p["daybased"]["lit_rules"])


@pytest.mark.parametrize("lift,fixed,pp", [("webster", 2800.0, 0.0), ("ramp", RAMP, 0.0),
                                            ("lever", 0.0, LEVER_PP), ("stair", 0.0, STAIR_PP)])
def test_lit_learning_does_not_discount_lift(tmp_path, lift, fixed, pp):
    towers = (1, 2, 3, 5)
    t = terms(tmp_path, {"daybased.lit.learning": True, "daybased.lit.lift": lift}, towers, name=lift)
    T = np.array(towers, dtype=float)
    assert np.allclose(t["lift_fixed"], fixed * T)          # Webster share / ramp: per tower, no 0.85^i
    assert np.allclose(t["lift_pp"], [pp] * len(towers))    # per-piece rate: no 0.85^i
    assert np.allclose(t["q"], 2500 * T * [F[x] for x in towers])        # the other stages keep learning
    assert np.allclose(t["build"], 2800 * T * [F[x] for x in towers])


@pytest.mark.parametrize("rules", ["realistic", "realistic_oxen"])
def test_realistic_rows_do_not_discount_lift(tmp_path, rules):
    proto = "Nuraghe a corridoio (protonuraghe)"
    t = terms(tmp_path, {"daybased.lit_rules": rules}, (2, 3, 5, 3),
              types=[proto, "Nuraghe (generico)", "Nuraghe complesso", proto], name=rules)
    assert np.allclose(t["lift_pp"], [LEVER_PP, STAIR_PP, STAIR_PP, LEVER_PP])
    assert (t["lift_fixed"] == 0).all()
    assert np.allclose(t["build"], 2800 * np.array([2 * F[2], 3 * F[3], 5 * F[5], 3 * F[3]]))
