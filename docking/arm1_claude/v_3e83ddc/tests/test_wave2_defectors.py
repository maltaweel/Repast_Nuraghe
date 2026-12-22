"""Wave 2 (D044): defectors, SCENARIOS.md 4.1 (A5_full_freerider): round(defector_frac N) sites drawn with
default_rng([seed, 99991]) after the start permutation, without replacement; defectors always refuse."""
import numpy as np

from wave2_helpers import build_tb_model


def test_defector_draw_after_start_permutation(fixture_cfg):
    m, p, d, sites = build_tb_model(fixture_cfg, seed=9, overrides={"cooperation.defector_frac": 0.2})
    n = len(sites)
    rng = np.random.default_rng([9, 99991])
    start = rng.permutation(n)
    exp = np.zeros(n, dtype=bool)
    exp[rng.choice(n, round(0.2 * n), replace=False)] = True
    assert np.array_equal(m.defector, exp) and m.defector.sum() == round(0.2 * n)
    assert np.array_equal(m.start_order, start)  # the start permutation is the same stream's first draw
    for i, a in m.agents.items():
        assert a.defector == bool(exp[i])


def test_defectors_always_refuse_without_a_draw(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=9, overrides={"cooperation.defector_frac": 0.2})
    a = next(a for a in m.agents.values() if a.defector)
    a.status = 1
    st = a.rng.bit_generator.state
    assert a.consider(0, 1.0, (1, 50, 0, 0, 0, 0.0, -1, None, (), True), 0) == (False, False)
    assert a.consider(0, 1.0, (1, 50, 0, 0, 0, 0.0, -1, None, (), True), 1) == (False, False)
    assert a.rng.bit_generator.state == st


def test_no_defectors_no_draw(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=9)
    assert not m.defector.any()
