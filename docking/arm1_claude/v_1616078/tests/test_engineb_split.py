"""Engine B 19.3 splitting (maxcrew, sea payload, split cost) and 19.6 oxen (no splits, yokes)."""
import numpy as np

from engineb_helpers import resolve
from model_b import site as S


def test_split_fewest_pieces(tmp_path):
    p, _ = resolve(tmp_path)
    m = np.array([450.0, 501.0, 1000.0, 2400.0, 1499.0])
    pm, crew, nsp = S.pieces(p, m, 100.0, 5, False, False)
    k = [1, 2, 2, 5, 3]
    assert nsp == sum(x - 1 for x in k)
    assert np.allclose(pm, np.repeat(m / k, k)) and (crew <= 5).all()
    # draw order kept: pieces of a block are consecutive
    assert np.allclose(pm[:3], [450.0, 250.5, 250.5])
    # fewest: one piece fewer would exceed the crew
    for mm, kk in zip(m, k):
        assert kk == 1 or np.ceil(mm / (kk - 1) / 100.0) > 5


def test_sea_payload_split(tmp_path):
    p, _ = resolve(tmp_path)
    m = np.array([2400.0, 1999.0, 4100.0])
    pm, crew, nsp = S.pieces(p, m, 100.0, 200, True, False)
    assert (pm <= 2000.0).all() and nsp == 1 + 0 + 2
    pm2, _, nsp2 = S.pieces(p, m, 100.0, 200, False, False)
    assert nsp2 == 0 and len(pm2) == 3


def test_oxen_no_split_two_men(tmp_path):
    p, _ = resolve(tmp_path, {"daybased.lit.oxen": True}, family="daybased_literature")
    m = np.array([2400.0, 60.0])
    pm, crew, nsp = S.pieces(p, m, 100.0, 1, False, True)
    assert nsp == 0 and list(crew) == [2, 2] and np.array_equal(pm, m)


def test_yokes(tmp_path):
    p, _ = resolve(tmp_path)
    f1 = 1 * 2 * 515 * 0.95 / (9.81 * 0.3)    # max mass for 1 yoke
    f2 = 2 * 2 * 515 * 0.80 / (9.81 * 0.3)
    f3 = 3 * 2 * 515 * 0.63 / (9.81 * 0.3)
    f4 = 4 * 2 * 515 * 0.63 / (9.81 * 0.3)
    y = S.yokes(p, np.array([f1 - 1, f1 + 1, f2 + 1, f3 + 1, 100.0]), 0.3)
    assert list(y) == [1, 2, 3, 4, 1] and f4 > f3 + 1


def test_split_cost_in_pool(tmp_path):
    """19.3: each cut adds split_cost_mh (1 MH) to the pool (p_coop 0: households of 5 cut blocks > 500 kg)."""
    from engineb_helpers import synthetic_sites, synthetic_spec
    from model_b.sim import IslandB
    p, _ = resolve(tmp_path, {"daybased.p_coop": 0})
    isl = IslandB(p, synthetic_spec(1, pool_q=100.0), synthetic_sites(1), 3).run()
    r = isl.runs[0]
    assert r.n_splits > 0 and abs(r.pool - (100.0 + r.n_splits * 1.0)) < 1e-9
