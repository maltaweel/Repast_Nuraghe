"""Random streams exactly as named in the parameter file."""
import numpy as np

from model import mechanisms as mech


def test_stream_specs(pd_):
    p, _ = pd_
    assert mech.stream_spec(p["seeds"]["site_stream"]) == ["seed", "uid_int"]
    assert mech.stream_spec(p["seeds"]["decision_stream"]) == ["seed", "uid_int", 7]
    assert mech.stream_spec(p["seeds"]["run_stream"]) == ["seed", 99991]
    assert mech.stream_spec(p["work_party"]["population_ceiling_redraw"]) == ["seed", 31337, "k"]
    assert p["time"]["phase_stream"] == 4242


def test_site_stream_order(pd_, fixture_cfg):
    """Site stream: one residents draw, then the blocks; decision stream untouched at init."""
    from conftest import build_model
    m = build_model(fixture_cfg, seed=9)
    p = m.p
    for a in m.agents.values():
        rng = np.random.default_rng([9, a.uidn])
        lo, hi = mech.residents_range(p, a.towers)
        assert a.residents_draw == rng.uniform(lo, hi)
        masses, _ = mech.draw_blocks(rng, p, a.towers, a.mf_site)
        assert np.array_equal(masses, a.block_masses)
        assert a.rng.random() == np.random.default_rng([9, a.uidn, 7]).random()


def test_run_stream_defectors(pd_, fixture_cfg):
    from conftest import build_model
    # SCENARIOS.md 4.1 (wave 2, C47): round(frac N) sites drawn without replacement after the start permutation
    m = build_model(fixture_cfg, seed=2, overrides={"cooperation.defector_frac": 0.5})
    rng = np.random.default_rng([2, 99991])
    rng.permutation(m.n)
    exp = np.zeros(m.n, dtype=bool)
    exp[rng.choice(m.n, int(round(0.5 * m.n)), replace=False)] = True
    assert np.array_equal(m.defector, exp) and m.defector.sum() == round(0.5 * m.n)


def test_uid_int():
    assert mech.uid_int("NID9067800") == 9067800
