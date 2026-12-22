"""Wave 3 (D049): levy (SCENARIOS.md 15.1) and master masons (15.2)."""
import math

import numpy as np

from test_wave3_helpers import run, w3_model

from model import wave3 as mw3

LEVY = {"share": 0.5, "min_towers": 2, "R_m": 15000, "days": 40}
MASONS = {"pool0": 2, "per_new": 3, "vault_share": 0.5, "need": "tholos",
          "exempt_types": ["Nuraghe a corridoio (protonuraghe)"]}


def test_levy_lists_and_budgets(fixture_cfg):
    m, p, d, sites = w3_model(fixture_cfg, {"switch.levy": LEVY}, seed=1)
    lv = m.world.levy
    tw = sites["TWR_N"].to_numpy()
    xy = sites[["x", "y"]].to_numpy()
    for i in range(m.n):
        if tw[i] < 2:
            assert i not in lv.lists
            continue
        dd = np.hypot(*(xy - xy[i]).T)
        want = [j for _d, j in sorted((dd[j], j) for j in range(m.n) if tw[j] < 2 and dd[j] <= 15000)]
        assert lv.lists[i] == want
    seat = next(i for i in lv.lists if lv.lists[i])
    a = m.agents[seat]
    lv.new_season(0)

    class T:
        levy = None

    t1, t2 = T(), T()
    s = lv.slot(a, t1)
    j = lv.lists[seat][0]
    b = m.agents[j]
    budget = 40  # ADD-4 S2: the budget is in levied days per community and season (was MH = days x share x B_j x hpd)
    assert s.j == j and s.hands == 0.5 * b.builders and math.isclose(s.left, budget)
    assert lv.slot(a, t1) is s  # one levied community per task (and season)
    lv.book(a, s, "quarry", budget * 0.5 * b.builders * 8, budget)  # ADD-4 S2: MH and the levied days booked
    s2 = lv.slot(a, t2)  # j's budget is spent: the next on the list
    assert s2 is None or s2.j != j
    lv.new_season(1)
    assert lv.slot(a, T()).j == j  # budgets reset each season


def test_levy_runs(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.levy": LEVY}, seed=1)
    rows = run(m)[0]
    assert m.finished and sum(r["mh_levy"] for r in rows) > 0
    for r in rows:  # levied hours are received help
        assert r["mh_levy"] <= r["mh_by_helpers"] + 1e-6
        assert math.isclose(r["mh_total"], r["mh_own"] + r["mh_by_helpers"], rel_tol=1e-9)


def test_master_pool_and_fifo(fixture_cfg):
    m, p, d, sites = w3_model(fixture_cfg, {"switch.masons": MASONS}, seed=1)
    ms = m.world.masons
    tw = sites["TWR_N"].to_numpy()
    need = np.array([t != MASONS["exempt_types"][0] for t in sites["TYPE"]])
    assert np.array_equal(ms.need, need)
    assert ms.slots[0] == 2 + int(tw[need].sum()) // 3 + 1 and len(ms.masters[0]) == 2

    class Tk:
        ready_abs, blocked = None, True

    ag = [m.agents[i] for i in np.flatnonzero(need)[:4]]
    tks = [Tk() for _ in ag]
    for k, (a, t) in enumerate(zip(ag, tks)):
        ms.request(a, t, 10.0 * k)
    assert [t.blocked for t in tks] == [False, False, True, True]
    assert tks[0].ready_abs == 0.0 and tks[1].ready_abs == 10.0  # first jobs: no walk
    ms.release(ag[0], 50.0)  # the master walks from ag[0] to the first in the queue
    dist = math.hypot(ms.x[ag[0].idx] - ms.x[ag[2].idx], ms.y[ag[0].idx] - ms.y[ag[2].idx])
    assert not tks[2].blocked and math.isclose(tks[2].ready_abs, 50.0 + dist / 1.39 / 3600 / 8)
    assert tks[3].blocked


def test_masons_run_with_one_build_credit_per_tower(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.masons": MASONS}, seed=1)
    rows = run(m)[0]
    assert m.finished and sum(r["mh_master"] for r in rows) > 0
    st = m.world.masons.stats()["0"]
    assert st["vaults_built"] == int(sum(a.towers for a in m.agents.values() if a.w3.mason_need))
    assert st["masters"] <= st["slots"]
    for a in m.agents.values():  # the split build stage credits the owner once per tower (no helpers on vaults)
        assert a.skill["build"] >= a.towers - 1e-9 or a.n_help_recv > 0
