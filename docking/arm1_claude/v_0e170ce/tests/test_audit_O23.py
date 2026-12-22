"""OP085 O23 (PARAMETERS.md 159 relay_min_flatm: 'no relay on routes cheaper than this'): C03 = 300 qualifies."""
from model import mechanisms as mech


def test_relay_at_the_minimum(pd_):
    p, _ = pd_
    f = {"mode": "land", "C03": float(p["cooperation"]["relay_min_flatm"])}
    assert mech.relay_eligible(p, f)
    f["C03"] -= 1.0
    assert not mech.relay_eligible(p, f)
