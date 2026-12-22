"""Block draws: lognormal, density mass factor, clipping, crossing block, tower assignment, splitting."""
import math

import numpy as np
import pytest

from model import mechanisms as mech


def test_draw_rule(pd_):
    p, _ = pd_
    s = p["stone"]
    for towers, cls in [(1, "basalt"), (3, "limestone/marble"), (2, "acid volcanic")]:
        mf = mech.mass_factor(p, cls)
        m, tw = mech.draw_blocks(np.random.default_rng([1, 42]), p, towers, mf)
        target = s["tonnes_per_tower"] * 1000 * towers * mf
        assert m.sum() >= target and m[:-1].sum() < target  # crossing block included, no more
        assert m.min() >= s["block_min_kg"] * mf - 1e-9 and m.max() <= s["block_max_kg"] * mf + 1e-9
        assert (np.diff(tw) >= 0).all() and tw.max() == towers - 1 and tw.min() == 0
        # same stream, same draws: lognormal(log(median x mf), sigma) then clip
        rng = np.random.default_rng([1, 42])
        ref = [min(max(rng.lognormal(math.log(s["block_median_kg"] * mf), s["block_sigma"]), s["block_min_kg"] * mf),
                   s["block_max_kg"] * mf) for _ in range(len(m))]
        assert np.allclose(m, ref, rtol=0, atol=0)


def test_mass_factor(pd_):
    p, _ = pd_
    assert mech.mass_factor(p, "basalt") == 3000 / p["stone"]["webster_density_kg_m3"]
    assert mech.mass_factor(p, "andesite") == 1.0  # other stones keep 2,386
    assert mech.hardness(p, "granite") == 2.0 and mech.hardness(p, "trachyte") == 1.0


def test_split_fewest_equal_pieces(pd_):
    p, d = pd_
    pull = d["pull_kg_per_person_short"]
    masses = np.array([100.0, 500.0, 2000.0, 2863.0])
    for party in [1, 2, 5, 40]:
        k = mech.split_counts(masses, pull, party)
        assert (np.ceil(masses / k / pull) <= party).all()
        with np.errstate(divide="ignore"):
            assert ((k == 1) | (np.ceil(masses / (k - 1) / pull) > party)).all()  # fewest
    k = mech.split_counts(np.array([5000.0]), pull, 100, p["sea"]["payload_kg"])
    assert k[0] == 3  # payload 2000 kg


def test_split_cost_in_quarry_task(pd_, fixture_cfg):
    from conftest import build_model
    m = build_model(fixture_cfg)
    a = next(iter(m.agents.values()))
    a.builders = 1  # forces splitting
    a.activate(0)
    tasks, _ = a.build_tasks(0, 0, 0)
    pieces, cuts = mech.tower_pieces(a.p, a.d, a.faces[0], a.tower_masses(0, a.faces[0]), 1)
    split = [c for c in tasks[0].chunks if c.label == "split"][0]
    assert cuts > 0 and split.amt == cuts * a.p["stages"]["split_cost_mh"]
    assert len(pieces) == len(a.tower_masses(0, a.faces[0])) + cuts


def test_batched_equals_sequential(pd_):
    p, _ = pd_
    for seed in range(30):
        for towers, cls in [(1, "basalt"), (2, "granite"), (5, "andesite"), (7, "limestone/marble")]:
            mf = mech.mass_factor(p, cls)
            a = mech.draw_blocks(np.random.default_rng([seed, 11]), p, towers, mf)
            b = mech.draw_blocks_sequential(np.random.default_rng([seed, 11]), p, towers, mf)
            assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
