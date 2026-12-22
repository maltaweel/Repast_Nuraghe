"""OP085 O7 (SCENARIOS.md 4.1, the headline: dimensions quarry_face, req_quarry, req_dress, req_build, relay; argmax
with a random tie-break draw): the headline learner has the req dimensions and draws (u_eps, u_pick) per dimension."""
import numpy as np
from audit_helpers import model

from model import mechanisms as mech


def test_headline_dimensions_and_draws(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.imitation": False})
    a = next(x for x in m.agents.values() if not x.near and len(x.faces) >= 2)
    a.activate(0)
    assert a.dims == ["face", "req_quarry", "req_dress", "req_build", "relay"]
    ref = np.random.default_rng()
    ref.bit_generator.state = a.rng.bit_generator.state
    a.start_tower({})
    u = [ref.random() for _ in range(1 + 2 * len(a.dims))]  # u_imit, then (u_eps, u_pick) per dimension
    eps = a.p["cooperation"]["epsilon"]
    want = {k: mech.eps_greedy_tb(a.qd[k], u[1 + 2 * n], u[2 + 2 * n], eps) for n, k in enumerate(a.dims)}
    assert a.rng.bit_generator.state == ref.bit_generator.state
    assert a.req == (want["req_quarry"], want["req_dress"], want["req_build"])
    assert a.strategy[0] == want["face"]


def test_random_tie_break():
    q = np.zeros(4)
    assert {mech.eps_greedy_tb(q, 0.5, up, 0.1) for up in (0.0, 0.3, 0.6, 0.9)} == {0, 1, 2, 3}
