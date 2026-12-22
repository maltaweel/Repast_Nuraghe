"""Wave 2 (D044): neighbours beyond the built table radius (R_m 20 km in the 27-cell factorial, SCENARIOS.md 4.5):
straight-line pairs from coordinates, with the same distance and walk time as the table (C51)."""
import math

from model import inputs, towerbase as mtb
from wave2_helpers import tb_params


def test_coordinate_pairs_equal_table_within_radius(fixture_cfg):
    p = tb_params()
    paths = inputs.model_paths(inputs.load_config(fixture_cfg))
    sites, _ = inputs.load_sites(paths)
    tab, _ = inputs.load_neighbours(p, paths, sites)
    co = mtb.coord_neighbours(p, sites, {})
    idx = {u: i for i, u in enumerate(sites["UID"])}
    for u in sites["UID"]:
        t = sorted((idx[v], dk, th) for v, dk, th in tab[u])
        assert [v for v, _dk, _t in t] == [v for v, _dk, _t in co[u]]  # index order, same pairs
        assert len(co[u]) == len(t) and (not t or co[u][0][0] == t[0][0])
        for (v1, d1, t1), (v2, d2, t2) in zip(t, co[u]):
            assert v1 == v2 and math.isclose(d1, d2, rel_tol=1e-12)
            if t1 == d1 * 1000 / 1.39 / 3600:  # walking pairs (the fixture has some sea pairs)
                assert math.isclose(t1, t2, rel_tol=1e-12)


def test_larger_radius_adds_pairs(fixture_cfg):
    paths = inputs.model_paths(inputs.load_config(fixture_cfg))
    sites, _ = inputs.load_sites(paths)
    near = mtb.coord_neighbours(tb_params(), sites, {})
    far = mtb.coord_neighbours(tb_params({"cooperation.R_m": 20000}), sites, {})
    assert sum(map(len, far.values())) > sum(map(len, near.values()))
    assert all(dk <= 20.0 for lst in far.values() for (_v, dk, _t) in lst)
