"""Engine B 19.2 / 19.3: site stream order, builders formula, block chunks."""
import math

import numpy as np

from engineb_helpers import resolve
from model_b import site as S


def test_builders_formula(tmp_path):
    p, _ = resolve(tmp_path)
    assert S.builders(p, 1, 1.0) == 50
    assert S.builders(p, 1, 0.9) == 50          # clamp 50
    assert S.builders(p, 2, 1.1) == 82          # round(75 * 1.1) = round(82.5) = 82 (half to even)
    assert S.builders(p, 3, 1.0) == 100
    assert S.builders(p, 7, 1.1) == 200         # clamp 200
    assert S.builders(p, 4, 1.02) == round(125 * 1.02)


def _manual(p, seed, uidn, towers, mf, patch=False):
    rng = np.random.default_rng([seed, uidn])
    u = rng.uniform(0.9, 1.1)
    B = S.builders(p, towers, u)
    target = 1350.0 * 1000 * towers * mf
    chunk = int(target / 450) + 16
    parts, tot = [], 0.0
    while tot < target:
        x = np.clip(rng.lognormal(math.log(450 * mf), 0.6, chunk), 60 * mf, 2400 * mf)
        parts.append(x)
        tot += x.sum()
    m = np.concatenate(parts)
    n = int(np.argmax(np.cumsum(m) >= target)) + 1
    extra = rng.random() if patch else None
    coop_draws = rng.random(B)
    return B, m[:n], extra, coop_draws


def test_stream_order_p_coop(tmp_path):
    p, _ = resolve(tmp_path, {"daybased.p_coop": 0.5})
    for seed, uidn, T in [(1, 9067800, 1), (7, 168700, 3), (3, 1697100, 2)]:
        B, m, coop, ps = S.site_draws(p, seed, uidn, T, 1350e3 * T, 1.0)
        B2, m2, _, draws = _manual(p, seed, uidn, T, 1.0)
        assert B == B2 and np.array_equal(m, m2)
        assert np.array_equal(coop, draws < 0.5) and ps == 0.5
        assert m[:-1].sum() < 1350e3 * T <= m.sum()  # crossing block included


def test_coop_vector_drawn_for_p0_and_p1(tmp_path):
    for pc in (0, 1):
        p, _ = resolve(tmp_path, {"daybased.p_coop": pc}, name=f"p{pc}")
        B, m, coop, _ = S.site_draws(p, 2, 4242, 1, 1350e3, 1.0)
        assert coop.sum() == (B if pc == 1 else 0)
    # the draw after the coop vector is the same whatever p is (the vector is always consumed)
    p0, _ = resolve(tmp_path, {"daybased.p_coop": 0}, name="a")
    p1, _ = resolve(tmp_path, {"daybased.p_coop": 1}, name="b")
    r0 = np.random.default_rng([2, 4242])
    r0.uniform(0.9, 1.1)
    S.draw_blocks(r0, p0, 1350e3, 1.0)
    r0.random(S.builders(p0, 1, np.random.default_rng([2, 4242]).uniform(0.9, 1.1)))
    assert np.array_equal(S.site_draws(p0, 2, 4242, 1, 1350e3, 1.0)[1], S.site_draws(p1, 2, 4242, 1, 1350e3, 1.0)[1])


def test_patchwork_extra_draw(tmp_path):
    p, _ = resolve(tmp_path, {"daybased.site_coop_prob": 0.5})
    seen = set()
    for uidn in range(100, 140):
        B, m, coop, ps = S.site_draws(p, 1, uidn, 1, 1350e3, 1.0)
        _, _, r, draws = _manual(p, 1, uidn, 1, 1.0, patch=True)
        assert ps == (1.0 if r < 0.5 else 0.0)
        assert np.array_equal(coop, draws < ps)
        seen.add(ps)
    assert seen == {0.0, 1.0}


def test_mass_factor_scales_median_clip_and_target_not_divisor(tmp_path):
    p, _ = resolve(tmp_path, {"daybased.lit.density": True}, family="daybased_literature")
    mf = 3000 / 2386
    B, m, _, _ = S.site_draws(p, 5, 777, 2, 2 * 1350e3 * mf, mf)
    _, m2, _, _ = _manual(p, 5, 777, 2, mf)
    assert np.array_equal(m, m2)
    assert m.min() >= 60 * mf - 1e-9 and m.max() <= 2400 * mf + 1e-9


def test_households():
    coop = np.array([1, 1, 0, 1, 0, 1, 1, 1, 1, 1, 0, 0], dtype=bool)
    assert list(S.households(coop, 5)) == [2, 2]       # [2 nc], [0 nc -> no crew], [2 nc] (last group smaller)
    assert list(S.households(~np.zeros(7, bool), 3)) == []
    assert list(S.households(np.zeros(7, bool), 3)) == [3, 3, 1]
