"""B001: logistic acceptance must not overflow for very large helper backlogs."""
import math
import yaml
from model import mechanisms as mech


def _p():
    with open("data/inputs/params/parameters_headline.yaml") as fh:
        return yaml.safe_load(fh)


def test_accept_prob_huge_backlog_is_zero_not_overflow():
    p = _p()
    assert mech.accept_prob(p, 0.5, 1e6, 5.0) == 0.0
    assert mech.accept_prob(p, 0.5, 14200.0, 5.0) == 0.0


def test_accept_prob_unchanged_in_normal_range():
    p = _p(); c = p["cooperation"]
    for tr, bk, d in [(0.5, 0.0, 0.0), (0.9, 30.0, 7.5), (0.3, 500.0, 9.9), (1.0, 14000.0, 0.1)]:
        z = c["beta0"] + c["beta1"] * tr - c["beta2"] * bk - c["beta3"] * d
        assert mech.accept_prob(p, tr, bk, d) == 1.0 / (1.0 + math.exp(-z))
