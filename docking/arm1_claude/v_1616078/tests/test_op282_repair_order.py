"""Ruling OP282 (SCENARIOS.md 13: "one build-stage repair task ... There is no help, and it competes with its other
work"; addendum j: capacity goes to the open tasks "in chain-stage order (quarry, dress, track, transport/relay,
build), then in the order the tasks were created"). The repair is a build-stage task (key 4) of the community's pool,
created at its draw (World.next_seq), never helped, worked by its own hands; "repairs first" (C62) is gone.
Finished and paused communities work their repairs in the same pool, after their held help parts of earlier stages."""
import math

import pytest

from test_wave3_helpers import w3_model

from model import helptime as mht
from model import wave3 as mw3
from model.community import ACTIVE, DONE, Chunk, Task

HPD, SD = 8.0, 90.0
MT = {"p_collapse": 1.0, "repair_frac": 0.5, "occupation_years": 450}


def test_done_helper_works_its_transport_part_before_a_huge_repair(fixture_cfg):
    """R019 seed 44 in miniature (model step, help run): the owner (4 hands) has its transport share; a DONE helper
    with 2 hands holds the join part (f = 2/6) of that transport. At the season start the helper's draw gives a
    repair of 1e6 MH (~700 seasons of its capacity). The part (transport, key 3) comes before the repair (build,
    key 4): the helper works it on days 0-20, then repairs on days 20-90. The owner's share (its 2/3 of the joinable
    haul, days 0-20, then a hoist it does alone, days 20-25) ends on day 25, the stage closes, its last build
    (5 days) ends on day 30 and the owner is DONE. Before OP282 the repair took the helper's
    whole season first ("repairs first"), the part waited, and the owner then deadlocked."""
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT, "cooperation.requests": True,
                                        "cooperation.max_asks": 0, "cooperation.imitation": False})
    assert m.joint and p["time"]["hours_per_day"] == HPD and p["time"]["season_days"] == SD
    o = next(a for a in m.agents.values() if a.towers == 1)
    h = next(a for a in m.agents.values() if a is not o)
    k = next(c for c, mem in enumerate(m.cohort_members) if o.idx in mem)
    m.cohort, m.season = k, 3  # cohort k unfinished: the step activates nobody else
    o.activate(m.season)
    m._active.add(o.idx)
    snap = m.snapshot()
    m.world.snap = snap
    o.start_tower(snap)
    o.builders = 4
    tr = Task("transport", [Chunk("transport", 960.0, join=True), Chunk("transport", HPD * 4 * 5)], 1.0)
    bd = Task("build", [Chunk("build", HPD * 4 * 5)], 1.0)
    o.tasks = [tr, bd]
    for tk in o.tasks:
        tk.seq = m.world.next_seq()
        tk.tower_idx = 0
    h.status, h.builders = DONE, 2
    h.w3.tower_mh, h.w3.tcharged = [0], {0: 2e6}  # its finished tower: the draw (p = 1) gives 0.5 x 2e6
    pt = mht.make_join_part(o, h, tr, 2, 1.0, 0.0, mht.REQ, m.world.next_seq())
    tr.req_part = pt
    assert pt.remaining_h() == pytest.approx(320.0) and tr.chunks[0].amt == pytest.approx(640.0)
    m.step()
    assert h.w3.mh_repair == pytest.approx(1e6)
    assert pt.done and pt.hours == pytest.approx(320.0)  # the part first: days 0-20 at 16 MH/day
    assert h.w3.mh_repair_done == pytest.approx(HPD * 2 * (SD - 20.0))  # then the repair, days 20-90 only
    assert o.status == DONE and o.mh["transport"] == pytest.approx(960.0 + 160.0)  # stage closed on day 25
    assert o.mh_own == pytest.approx(640.0 + 160.0 + 160.0)
    assert o.finish_season == 3 and o._t_in_season == pytest.approx(30.0)  # tower done on day 30
    m.step()  # no RuntimeError: the helper keeps repairing, nothing waits on it
    assert h.w3.mh_repair_done == pytest.approx(HPD * 2 * (2 * SD - 20.0))


def _active(m, idx, B, tasks):
    a = m.agents[idx]
    a.status, a.builders = ACTIVE, B
    a.tower_tonnes = 1.0
    a.tasks = list(tasks)
    m._active.add(idx)
    return a


def _seq(m, tk):
    tk.seq = m.world.next_seq()
    tk.tower_idx = 0
    return tk


def _owner_with_repair(m):
    """Owner (2 hands, 16 MH/day): own build b1 (created before the repair, 10 days), then a quarry q2 and a build
    b2 (the tail) both created after it; the repair (20 days of its hands) is created between b1 and q2."""
    b1 = _seq(m, Task("build", [Chunk("build", 160.0)], 1.0))
    rep = mw3.Repair(320.0, m.world.next_seq())
    q2 = _seq(m, Task("quarry", [Chunk("quarry", 160.0)], 1.0))
    b2 = _seq(m, Task("build", [Chunk("lift", 1e12)], 1.0))
    a = _active(m, 0, 2, [b1, q2, b2])
    a.w3.repairs = [rep]
    a.w3.mh_repair = 320.0
    return a, rep


@pytest.mark.parametrize("help_on", [True, False])
def test_active_owner_repair_in_stage_then_creation_order(fixture_cfg, help_on):
    """An ACTIVE owner with own tasks only (no parts). Asserted order: the earlier-created build b1 (days 0-10), the
    later-created quarry q2 (stage 0 before build: days 10-20), the repair (build, created before b2: days 20-40),
    then the later-created build b2 (days 40-90). Same in the help run (SeasonSim) and in the run with no help switch
    (execute_season)."""
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT, "cooperation.requests": help_on,
                                        "cooperation.imitation": False})
    assert m.joint is help_on
    a, rep = _owner_with_repair(m)
    snap = m.snapshot()
    m.world.snap = snap
    if help_on:
        mht.SeasonSim(m, 0, snap, [a.idx]).run()
    else:
        a.execute_season(0, snap)
    assert a.mh["build"] == pytest.approx(160.0) and a.mh["quarry"] == pytest.approx(160.0)
    assert a.w3.mh_repair_done == pytest.approx(320.0) and not a.w3.repairs
    assert a.mh["lift"] == pytest.approx(HPD * 2 * 50.0)
    assert a.mh_own == pytest.approx(HPD * 2 * 70.0)  # the repair is outside the own / total MH


def test_later_collapse_is_a_new_task_in_creation_order(fixture_cfg):
    """Each draw with n > 0 is one new repair task (World.next_seq at the draw), not added to an open one."""
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT})
    a = m.agents[0]
    a.w3.tower_mh, a.w3.tcharged = [0], {0: 1000.0}
    mw3.maintenance_draws(m)
    mw3.maintenance_draws(m)
    assert [r.amt for r in a.w3.repairs] == [500.0, 500.0]
    assert a.w3.repairs[0].seq < a.w3.repairs[1].seq and a.w3.repair_h == 1000.0
    assert a.w3.mh_repair == 1000.0 and all(r.key()[0] == mht.STAGE_KEY["build"] for r in a.w3.repairs)


def test_master_wait_lends_the_hands_to_the_repair(fixture_cfg):
    """A head that cannot be worked (its master arrives on day 30, 15.2) lets the repair take the hands until then,
    even though the head comes first in the order; the head then gets them back (no help run)."""
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT})
    vault = _seq(m, Task("build", [Chunk("build", 1e12)], 1.0))
    vault.ready_abs = 30.0
    rep = mw3.Repair(1e9, m.world.next_seq())
    a = _active(m, 0, 2, [vault])
    a.w3.repairs = [rep]
    snap = m.snapshot()
    m.world.snap = snap
    a.execute_season(0, snap)
    assert a.w3.mh_repair_done == pytest.approx(HPD * 2 * 30.0)
    assert a.mh_own == pytest.approx(HPD * 2 * 60.0) and math.isclose(rep.amt, 1e9 - HPD * 2 * 30.0)


@pytest.mark.parametrize("status", [ACTIVE, DONE])
def test_open_repair_counts_in_backlog_and_lowers_acceptance(fixture_cfg, monkeypatch, status):
    """OP283 (SCENARIOS.md 4.1 "j's open tasks"): an open repair is an open task of the pool, so backlog_days counts
    its remaining MH / (B x hours_per_day), for an ACTIVE or a finished community alike; the acceptance probability
    (same trust, same distance) is lower, and the live acceptance path (consider -> accept_backlog) sees it."""
    from model import community as mc
    from model import mechanisms as mech
    m, p, d, _ = w3_model(fixture_cfg, {"switch.maintenance": MT, "cooperation.requests": True,
                                        "cooperation.imitation": False})
    assert m.joint and p["cooperation"]["beta2"] > 0 and p["cooperation"].get("accept_fixed") is None
    h = m.agents[1]
    h.status, h.builders, h.defector = status, 4, False
    h.tasks = [_seq(m, Task("build", [Chunk("build", 320.0)], 1.0))] if status == ACTIVE else []
    snap = m.snapshot()
    b0 = h.backlog_days()
    assert b0 == (pytest.approx(320.0 / (4 * HPD)) if status == ACTIVE else 0.0)
    h.w3.repairs = [mw3.Repair(640.0, m.world.next_seq()), mw3.Repair(320.0, m.world.next_seq())]
    b1 = h.backlog_days()
    assert b1 == pytest.approx(b0 + 960.0 / (4 * HPD))
    tr0 = p["cooperation"]["trust0"]
    assert mech.accept_prob(p, tr0, b1, 2.0) < mech.accept_prob(p, tr0, b0, 2.0)
    seen = []
    real = mech.accept_prob
    monkeypatch.setattr(mc.mech, "accept_prob", lambda pp, tr, bl, dk: seen.append(bl) or real(pp, tr, bl, dk))
    h.consider(0, 2.0, snap[h.idx], 0, 0.0)
    assert seen == [pytest.approx(b1)]  # the live backlog, repairs included (not the snapshot's)
