"""OP085 B2 (D056): inter-site help candidates are the sites within 10,000 m in STRAIGHT LINE (SCENARIOS.md 19.4,
SC:816 "the nearest started, unfinished site within 10,000 m (straight line; sea-aware distance when sea is on)").
The sea-aware distance only orders the candidates and prices the walk, in the direction the helpers travel (people
table row src = the finished site, tgt = the target); no pair beyond 10 km straight line is added, and a one-way
sea journey does not shorten the other direction."""
import math

import pandas as pd
import pytest

from engineb_helpers import ROOT, resolve, synthetic_sites
from model_b.run import help_neighbours

V = 1.39 * 3600.0  # walking metres per hour


@pytest.fixture(scope="module")
def pairs():
    import geopandas as gpd
    nb = pd.read_parquet(ROOT / "data/processed/site_neighbours.parquet", columns=["UID_a", "UID_b", "dist_km"])
    near = nb[(nb["dist_km"] > 3) & (nb["dist_km"] < 9)].iloc[0]
    g = gpd.read_file(ROOT / "data/nurnet_nuraghi_7167_v2.gpkg", layer="sites").set_index("UID")
    a = near["UID_a"]
    # a site > 10 km away in straight line from `a` (absent from the 10 km neighbour table)
    d = g.geometry.distance(g.geometry[a])
    far = d[(d > 12000) & (d < 20000)].index[0]
    return a, near["UID_b"], float(near["dist_km"]) * 1000.0, far, float(d[far])


def nbrs(tmp_path, uids, rows):
    p, _ = resolve(tmp_path, {"daybased.inter_site_help": True}, name="b2")
    sites = synthetic_sites(len(uids))
    sites["UID"] = uids
    ps = tmp_path / "people.csv"
    pd.DataFrame(rows, columns=["src_UID", "kind", "tgt_UID", "kx", "ky", "t_sea_h", "t_walk_h"]).to_csv(ps, index=False)
    return help_neighbours(p, sites, ps), help_neighbours(p, sites, None)


def test_sea_journey_does_not_extend_the_straight_line_radius(tmp_path, pairs):
    a, b, dab, far, dfar = pairs
    assert dfar > 10000
    # a short sea journey a <-> far (1 h = 5,004 m of walking) in both directions
    sea, land = nbrs(tmp_path, [a, b, far], [(a, "site", far, 0, 0, 1.0, 9.0), (far, "site", a, 0, 0, 1.0, 9.0)])
    assert all(j != 2 for _, j in sea[0]) and sea[2] == []   # far is not a candidate: > 10 km straight line
    assert sea[0] == land[0] == [(dab, 1)]


def test_sea_distance_is_directional(tmp_path, pairs):
    a, b, dab, far, dfar = pairs
    t = 0.5 * dab / V  # a sea journey a -> b worth half the straight-line distance, none listed for b -> a
    sea, _ = nbrs(tmp_path, [a, b], [(a, "site", b, 0, 0, t, 9.0)])
    assert sea[0] == [(pytest.approx(0.5 * dab), 1)]
    assert sea[1] == [(dab, 0)]                                # the reverse direction keeps the straight line
    assert math.isclose(sea[0][0][0], t * V)
