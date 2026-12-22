"""Engine B 19.4 inter-site help: nearest started unfinished site within 10 km, next-morning join, walk MH."""
import math

from engineb_helpers import resolve, synthetic_sites, synthetic_spec
from model_b.sim import IslandB


def island(tmp_path, ov, nb, trips, name="h"):
    p, _ = resolve(tmp_path, ov, name=name)
    n = len(trips)
    return IslandB(p, synthetic_spec(n, trip=trips, pool_q=2000.0), synthetic_sites(n), 11, nb).run()


# site 0 finishes first; site 1 is nearer (2 km) than site 2 (4 km); site 3 is far (beyond the list = > 10 km)
NB = [[(2000.0, 1), (4000.0, 2)], [(2000.0, 0), (3000.0, 2)], [(3000.0, 1), (4000.0, 0)], []]
TRIPS = [0.3, 4.0, 4.0, 4.0]


def test_helpers_go_to_nearest_unfinished_and_join_next_morning(tmp_path):
    base = island(tmp_path, {"daybased.p_coop": 1}, NB, TRIPS, name="nohelp")
    isl = island(tmp_path, {"daybased.p_coop": 1, "daybased.inter_site_help": True}, NB, TRIPS)
    r0, r1 = isl.runs[0], isl.runs[1]
    d0 = isl.finish_day(r0.t_fin)
    assert r1.joins[0] == (d0 * 8.0, r0.n_coop)
    assert r1.n_helpers >= r0.n_coop and r1.walk_mh >= r0.n_coop * 2000 / 1.39 / 3600 - 1e-9
    assert r1.t_fin < base.runs[1].t_fin
    # the far site gets nobody
    assert isl.runs[3].n_helpers == 0 and isl.runs[3].t_fin == base.runs[3].t_fin
    # site 0 itself is unchanged by help (help only goes to unfinished sites)
    assert r0.t_fin == base.runs[0].t_fin
    rows = isl.rows(False)
    x = rows[1]
    help_h = sum(n * (r1.t_fin - t) for t, n in r1.joins)
    assert math.isclose(x["mh_help"], help_h + r1.walk_mh)
    assert math.isclose(x["mh_total"], r1.B * r1.t_fin + help_h + r1.walk_mh)


def test_group_moves_on_with_absorbed_helpers(tmp_path):
    isl = island(tmp_path, {"daybased.p_coop": 1, "daybased.inter_site_help": True}, NB, TRIPS, name="chain")
    r0, r1, r2 = isl.runs[0], isl.runs[1], isl.runs[2]
    # sites 1 and 2 finish later; whichever finishes first sends its cooperators + absorbed helpers to the other
    first, second = (r1, r2) if r1.t_fin <= r2.t_fin else (r2, r1)
    if isl.finish_day(first.t_fin) < isl.finish_day(second.t_fin):
        assert second.joins[-1][1] == first.n_coop + first.absorbed


def test_non_cooperators_never_help(tmp_path):
    isl = island(tmp_path, {"daybased.p_coop": 0, "daybased.inter_site_help": True}, NB, TRIPS, name="pc0")
    assert all(r.n_helpers == 0 and not r.joins for r in isl.runs)


def test_help_off_by_default(tmp_path):
    isl = island(tmp_path, {}, NB, TRIPS, name="off")
    assert all(not r.joins for r in isl.runs)


def test_sea_aware_distance(tmp_path):
    """help_neighbours: a people-sea journey shorter than the straight line replaces it in the direction travelled,
    for pairs within 10 km in straight line (D056, OP085 B2; tests/test_engineb_audit_B2.py)."""
    import pandas as pd
    from engineb_helpers import ROOT
    from model_b.run import help_neighbours
    p, _ = resolve(tmp_path, {"daybased.inter_site_help": True}, name="nbs")
    nb = pd.read_parquet(ROOT / "data/processed/site_neighbours.parquet")
    pr = nb[(nb["dist_km"] > 6) & (nb["dist_km"] < 9)].iloc[0]
    sites = synthetic_sites(3)
    sites["UID"] = [pr["UID_a"], pr["UID_b"], "NID0168700"]
    ps = tmp_path / "people.csv"
    pd.DataFrame({"src_UID": [pr["UID_a"]], "kind": ["site"], "tgt_UID": [pr["UID_b"]], "kx": [0], "ky": [0],
                  "t_sea_h": [1.0], "t_walk_h": [9.0]}).to_csv(ps, index=False)
    out = help_neighbours(p, sites, ps)
    assert (1.0 * 1.39 * 3600, 1) in out[0] and (pr["dist_km"] * 1000.0, 0) in out[1]
