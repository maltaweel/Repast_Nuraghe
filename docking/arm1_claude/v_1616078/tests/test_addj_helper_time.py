"""Addendum 2026-11-07j (helper time, engine A, all help modes): one daily pool per community shared by its own tasks
and its accepted help parts; no reservation; join part = f x MH (+ walk), f = h_eff / (B_owner + h_eff), a task of
the helper worked whenever the stage's upstream allows; handover part = the whole stage; capacity to open tasks in
chain-stage order then creation order; parts persist across seasons and are not asked again; backlog_days counts open
parts; levy and lintel helpers follow the same rule; max_seasons with towers under way is an error; no season without
man-hours on the open tasks of every started site (deadlock error; waits behind a helper's queue are counted)."""
import math

import pytest

from model import helptime as mht
from model.community import ACTIVE, DONE, Chunk, Task

HPD, SD = 8.0, 90.0


def _model(cfg, **ov):
    from conftest import build_model
    m = build_model(cfg, seed=1, overrides={"cooperation.imitation": False, **ov})
    assert m.p["time"]["hours_per_day"] == HPD and m.p["time"]["season_days"] == SD
    return m


def _site(m, idx, B, tasks):
    """Community idx ACTIVE with builders B and these own tasks, plus a tail task that never ends this season (no
    tower finishes in these unit tests)."""
    a = m.agents[idx]
    a.status, a.builders = ACTIVE, B
    a.tower_tonnes = 1.0
    tail = Task("build", [Chunk("lift", 1e12)], 1.0)
    a.tasks = list(tasks) + [tail]
    for tk in a.tasks:
        tk.seq = m.world.next_seq()
        tk.tower_idx = 0
    m._active.add(idx)
    return a


def _season(m, season=0):
    snap = m.snapshot()
    m.world.snap = snap
    act = sorted(i for i, a in m.agents.items() if a.status == ACTIVE)
    return mht.SeasonSim(m, season, snap, act).run()


def _q(amt, cap=math.inf, f=1.0):
    return Task("quarry", [Chunk("quarry", amt, disc=True, join=True, cap=cap)], f)


def _join(m, owner, helper, task, hands, fh=1.0, walk=0.0):
    return mht.make_join_part(owner, helper, task, hands, fh, walk, mht.REQ, m.world.next_seq())


def test_shared_daily_pool_no_reservation(fixture_cfg):
    """The helper's 10 hands are one pool: 4 on the help part (quarry, stage 0) while it lasts, the rest on its own
    build; accepting reserved nothing and the pool is used in full."""
    m = _model(fixture_cfg)
    o_tk = _q(1200.0)
    o = _site(m, 0, 2, [o_tk])
    h = _site(m, 1, 10, [])
    pt = _join(m, o, h, o_tk, 4)
    assert pt.chunks[-1].amt == pytest.approx(4 / 6 * 1200.0) and o_tk.chunks[0].amt == pytest.approx(2 / 6 * 1200.0)
    assert h.own_days() == SD and h.free_days() == SD  # no days set aside
    _season(m)
    t = 800.0 / (HPD * 4)  # the part's 800 base at 4 hands
    assert pt.done and pt.hours == pytest.approx(HPD * 4 * t)
    assert h.mh_own == pytest.approx(HPD * (6 * t + 10 * (SD - t)))
    assert h.mh_own + pt.hours == pytest.approx(HPD * 10 * SD)  # the whole pool worked
    assert o.mh_helpers == pytest.approx(pt.hours)


def test_chain_stage_then_creation_order(fixture_cfg):
    """Helper (4 hands) holds a dress part (created first), then two quarry parts, and has its own dress task created
    before the dress part: quarry parts first (creation order), then its own dress, then the dress part."""
    m = _model(fixture_cfg)
    day = HPD * 4  # base per day at 4 hands
    d1 = Task("dress", [Chunk("dress", 40 * day * 2, disc=True, join=True)], 1.0)
    q2, q3 = _q(20 * day * 2), _q(20 * day * 2)
    own_dress = Task("dress", [Chunk("dress", 20 * day, disc=True, join=True)], 1.0)
    h = _site(m, 0, 4, [own_dress])
    o1, o2, o3 = _site(m, 1, 4, [d1]), _site(m, 2, 4, [q2]), _site(m, 3, 4, [q3])
    p1 = _join(m, o1, h, d1, 4)  # f = 1/2 of each owner's stage
    p2 = _join(m, o2, h, q2, 4)
    p3 = _join(m, o3, h, q3, 4)
    assert p1.seq < p2.seq < p3.seq and own_dress.seq < p1.seq
    _season(m)
    assert p2.done and p3.done  # days 0-20 and 20-40
    assert h.mh["dress"] == pytest.approx(20 * day)  # own dress days 40-60
    assert p1.chunks[0].amt == pytest.approx(40 * day - 30 * day)  # the dress part: days 60-90 only


def test_join_part_proceeds_while_owner_idle(fixture_cfg):
    """The owner's hands are all on an earlier-created quarry part it holds for a third site (days 0-40); the
    helper's share of the owner's quarry is worked from day 0 anyway; the owner's dress starts after its own share."""
    m = _model(fixture_cfg)
    o_tk = _q(1600.0)
    dress = Task("dress", [Chunk("dress", 1e9, disc=True, join=True)], 1.0)
    third_tk = _q(1e9)
    third = _site(m, 2, 2, [third_tk])
    o = _site(m, 0, 2, [o_tk, dress])
    other = _join(m, third, o, third_tk, 2)  # o's hands go there first (quarry, created earlier)
    other.chunks[-1].amt = 40 * HPD * 2  # 40 days of o's 2 hands
    o_tk.seq = m.world.next_seq()  # o's own quarry share comes after that part (creation order)
    h = _site(m, 1, 4, [])
    pt = _join(m, o, h, o_tk, 4)  # f = 4/6
    _season(m)
    assert pt.done and pt.hours == pytest.approx(1600.0 * 4 / 6)  # done by day 33.3, while o worked elsewhere
    t_dress = 40 + (1600.0 / 3) / (HPD * 2)
    assert o.mh["dress"] == pytest.approx(HPD * 2 * (SD - t_dress))


def test_next_stage_waits_for_both_parts(fixture_cfg):
    """Owner (4 hands) finishes its 4/6 share at day 30 and idles; the helper's 2/6 share waits for the helper's own
    earlier quarry (50 days), then takes 30 days: the owner's dress starts at day 80, not 30."""
    m = _model(fixture_cfg)
    o_tk = _q(1440.0)
    o = _site(m, 0, 4, [o_tk, Task("dress", [Chunk("dress", 1e9, disc=True, join=True)], 1.0)])
    h = _site(m, 1, 2, [_q(50 * HPD * 2)])
    pt = _join(m, o, h, o_tk, 2)
    _season(m)
    assert pt.done and pt.hours == pytest.approx(480.0)
    assert o.mh["quarry"] == pytest.approx(1440.0) and o.mh_own == pytest.approx(960.0 + HPD * 4 * 10)
    assert o.mh["dress"] == pytest.approx(HPD * 4 * (SD - 80.0))


def test_handover_whole_stage_is_the_helpers_task(fixture_cfg):
    """Handover: the helper performs the whole quarry task (setup, splits, base x its skill) on its pool; the owner
    does none of it and the helper gets the stage credit; on a relay the owner's leg 2 waits for the helper's leg 1."""
    m = _model(fixture_cfg, **{"cooperation.help_mode": "handover"})
    q = Task("quarry", [Chunk("setup", 200.0), Chunk("split", 50.0),
                        Chunk("quarry", 1000.0, disc=True, join=True)], 1.0)
    o = _site(m, 0, 4, [q])
    h = _site(m, 1, 10, [])
    o.skill = {"quarry": 0.0, "dress": 0.0, "build": 0.0}
    pt = mht.make_handover_part(o, h, q, 10, 0.8, 10 * 0.5, mht.REQ, m.world.next_seq())
    assert not q.chunks and pt.handover
    reps = _season(m)
    assert pt.done and pt.hours == pytest.approx(200 + 50 + 1000 * 0.8) and pt.walk_h == pytest.approx(5.0)
    assert o.mh["quarry"] == pytest.approx(800.0) and o.mh["setup"] == pytest.approx(200.0)
    assert o.mh_own == pytest.approx(HPD * 4 * (SD - 1055.0 / (HPD * 10)))  # none of the stage; the next waits
    assert o.skill["quarry"] == 0.0 and (h.idx, o.idx, "quarry", 0.0, 0.0, 1.0) in reps
    # relay: leg 1 by the helper, leg 2 by the owner after leg 1
    m = _model(fixture_cfg, **{"cooperation.help_mode": "handover"})
    tr = Task("transport", [Chunk("transport", 800.0, join=True, relay=True, amt2=600.0),
                            Chunk("transport", 40.0)], 1.0)
    o = _site(m, 0, 5, [tr])
    h = _site(m, 1, 10, [])
    pt = mht.make_handover_part(o, h, tr, 10, 1.0, 0.0, mht.REQ, m.world.next_seq())
    _season(m)
    t1 = 800.0 / (HPD * 10)
    assert pt.done and pt.hours == pytest.approx(800.0)
    assert o.mh_own == pytest.approx(HPD * 5 * (SD - t1))  # leg 2, hoist, then the tail: only after leg 1
    assert o.mh["transport"] == pytest.approx(800.0 + 640.0)


def test_part_persists_across_seasons_and_is_not_asked_again(fixture_cfg):
    m = _model(fixture_cfg, **{"cooperation.accept_fixed": 1.0})
    o = next(a for a in m.agents.values() if len(a.neighbours) >= 2)
    j = o.neighbours[0][0]
    o_tk = _q(5 * HPD * 150.0)  # 3 helper hands + 2 owner: helper share 3/5 = 150 days at 3 hands
    _site(m, o.idx, 2, [o_tk])
    h = _site(m, j, 3, [])
    o.skill = {"quarry": 0.0, "dress": 0.0, "build": 0.0}
    h.skill = {"quarry": 0.0, "dress": 0.0, "build": 0.0}
    pt = _join(m, o, h, o_tk, 3)
    o_tk.req_part = pt
    reps = _season(m, 0)
    assert not pt.done and pt in h.held and pt.hours == pytest.approx(HPD * 3 * SD)
    assert not [r for r in reps if r[5] > 0]  # no credit before the stage is done
    snap = m.snapshot()
    m.world.snap = snap
    o.req = (1, 1, 1)
    o_tk.req_part = None
    o.plan_requests(snap)
    assert any(st.task is o_tk for st in o.req_states)  # without its part it would be asked...
    o_tk.req_part = pt
    o.plan_requests(snap)
    assert all(st.task is not o_tk for st in o.req_states)  # ... with it, never again
    o.req_states = []
    reps = _season(m, 1)
    assert pt.done and pt not in h.held and pt.hours == pytest.approx(HPD * 3 * 150.0)
    assert (h.idx, o.idx, "quarry", 0.0, 0.0, 1.0) in reps  # f = 3/5 > 0.5: the helper's credit, once
    for r in reps:
        m.agents[r[0]].apply_report(*r[1:])
    assert h.skill["quarry"] == 1.0 and o.skill["quarry"] == 0.0


def test_backlog_days_includes_open_help_parts(fixture_cfg):
    m = _model(fixture_cfg)
    o_tk = _q(1200.0)
    o = _site(m, 0, 2, [o_tk])
    h = _site(m, 1, 4, [Task("dress", [Chunk("dress", 640.0, disc=True, join=True)], 0.5)])
    h.tasks = h.tasks[:1]
    b0 = h.backlog_days()
    assert b0 == pytest.approx(320.0 / (4 * HPD))
    pt = _join(m, o, h, o_tk, 4, fh=0.9, walk=16.0)
    assert h.backlog_days() == pytest.approx((320.0 + 800.0 * 0.9 + 16.0) / (4 * HPD))
    h.status, h.tasks = DONE, []  # a finished community holding a part still has a backlog
    assert h.backlog_days() == pytest.approx(pt.remaining_h() / (4 * HPD)) and h.backlog_days() > 0
    h.held = []
    assert h.backlog_days() == 0.0


def test_levy_part_is_a_task_of_the_levied_community(fixture_cfg):
    """15.1 under addendum j: the levied party (share x B_j hands) takes lh / (B + lh) of the seat's quarry as a task
    of j on j's pool, inside j's levy days; the part stays with j into the next season."""
    from test_wave3_helpers import w3_model
    LEVY = {"share": 0.5, "min_towers": 2, "R_m": 15000, "days": 40}
    m, p, *_ = w3_model(fixture_cfg, {"switch.levy": LEVY, "cooperation.requests": False}, seed=1)
    assert m.joint
    lv = m.world.levy
    seat = next(i for i in lv.lists if lv.lists[i] and m.agents[lv.lists[i][0]].builders >= 4)
    j = lv.lists[seat][0]
    Bj = m.agents[j].builders
    lh = 0.5 * Bj
    a_tk = _q(1e6)
    a = _site(m, seat, 6, [a_tk])
    b = _site(m, j, Bj, [Task("dress", [Chunk("dress", 1e9, disc=True, join=True)], 1.0)])
    lv.new_season(0)
    _season(m, 0)
    pt = a_tk.levy_part
    assert pt and pt.kind == mht.LEVY and pt.idx == j and pt in b.held
    assert pt.hours == 0.0 and lv.used[j] == pytest.approx(40.0)
    assert a.w3.mh_levy == pytest.approx(HPD * lh * 40.0)
    assert b.mh_own == pytest.approx(HPD * (Bj * SD - lh * 40.0))  # the levy comes out of j's own pool
    assert pt.chunks[0].amt == pytest.approx(lh / (6 + lh) * 1e6 - HPD * lh * 40.0)
    lv.new_season(1)
    _season(m, 1)
    assert a_tk.levy_part is pt and lv.used[j] == pytest.approx(40.0)  # same part, next season's levy days


def test_lintel_helpers_work_their_share_on_their_pool(fixture_cfg, monkeypatch):
    """14.10 under addendum j: each accepting helper's share (hands share) and walk are parts on its own pool; the
    build waits for the lintel (asserted on the schedule's times: the build's first work starts no earlier than the
    last work on the lintel's parts and the lintel task's completion); mh_lintel and the edges are booked as they are
    worked."""
    from test_wave3_lintel import _setup
    m, p, a, lt, snap = _setup(fixture_cfg, 1.0)
    from model import wave3 as mw3
    mw3.lintel_asks(m, [a.idx], snap)
    assert not lt.blocked and lt.parts and all(pt.kind == mht.LINTEL for pt in lt.parts)
    crew, mh = lt.lintel
    hands = a.builders + sum(m.agents[pt.idx].builders for pt in lt.parts)
    assert lt.chunks[0].amt == pytest.approx(mh * a.builders / hands)
    for pt in lt.parts:
        b = m.agents[pt.idx]
        assert pt in b.held and pt.chunks[-1].amt == pytest.approx(mh * b.builders / hands)
        assert b.own_days() == SD  # nothing reserved
    for pt in lt.parts:
        m.agents[pt.idx].status = ACTIVE
        m.agents[pt.idx].tasks = [Task("build", [Chunk("lift", 1e12)], 1.0)]
        m._active.add(pt.idx)
    a.tower_tonnes = 1.0
    a.tasks.append(Task("build", [Chunk("lift", 1e12)], 1.0))  # no tower finishes in this unit test
    m._active.add(a.idx)
    work, done_t = [], {}  # audit J3: (t0, t1, own, obj) of every work interval; completion time of each owner task
    adv, tdone = mht.SeasonSim._advance, mht.SeasonSim._task_done

    def _advance(self, ms, T):
        if T > ms.t:
            work.extend((ms.t, T, e.own, e.obj) for e in ms.alloc)
        return adv(self, ms, T)

    def _task_done(self, ow, task, T):
        done_t[id(task)] = T
        return tdone(self, ow, task, T)
    monkeypatch.setattr(mht.SeasonSim, "_advance", _advance)
    monkeypatch.setattr(mht.SeasonSim, "_task_done", _task_done)
    a_next = {id(t) for t in a.tasks if t is not lt}  # the owner's build tasks after the lintel (and the tail)
    _season(m)
    assert all(pt.done for pt in lt.parts) and a.tasks[0] is not lt  # the lintel was moved; the build follows
    lparts = {id(pt) for pt in lt.parts}
    t_parts = max(t1 for t0, t1, own, obj in work if not own and id(obj) in lparts)  # last work on a lintel part
    t_lintel = done_t[id(lt)]
    builds = [t0 for t0, t1, own, obj in work if own and id(obj) in a_next]
    assert t_parts > 0 and t_lintel >= t_parts - 1e-9 and builds
    assert min(builds) >= t_lintel - 1e-9  # the build's first work waits for the lintel
    for pt in lt.parts:
        b = m.agents[pt.idx]
        assert a.edges[(pt.idx, "transport", "work")] == pytest.approx(mh * b.builders / hands)
        assert b.mh_given["transport"] == pytest.approx(mh * b.builders / hands)
        assert b.mh_own < HPD * b.builders * SD  # the share came out of its own pool
    assert a.mh["lintel"] == pytest.approx(sum(a.edges[(pt.idx, "transport", k)] for pt in lt.parts
                                               for k in ("work", "walk")) + mh * a.builders / hands)


def test_max_seasons_with_towers_under_way_is_an_error(fixture_cfg):
    from conftest import build_model
    m = build_model(fixture_cfg, seed=1, overrides={"time.max_seasons": 3})
    with pytest.raises(RuntimeError, match="max_seasons"):
        m.run()
    m = build_model(fixture_cfg, seed=1, overrides={"time.max_seasons": 3, "cooperation.requests": False})
    with pytest.raises(RuntimeError, match="max_seasons"):  # every engine-A run, help or not
        m.run()


def test_a_season_with_no_man_hours_anywhere_raises(fixture_cfg, monkeypatch):
    """The R151 failure: started sites, no man-hour on any open task all season -> error (deadlock)."""
    m = _model(fixture_cfg)
    _site(m, 0, 2, [_q(1000.0)])
    monkeypatch.setattr(mht.SeasonSim, "_recompute", lambda self, ms, T: setattr(ms, "alloc", []))
    with pytest.raises(RuntimeError, match="deadlock"):
        _season(m)


def test_every_started_site_works_each_season_or_its_wait_is_counted(fixture_cfg):
    """Each season every started, unfinished site has MH on its open tasks (own or held parts); a site whose own
    share is done and whose helper works on earlier-ordered tasks all season is counted (C91), not silent."""
    m = _model(fixture_cfg)
    o_tk = _q(600.0)
    o = _site(m, 0, 4, [o_tk, Task("dress", [Chunk("dress", 1e9, disc=True, join=True)], 1.0)])
    h = _site(m, 1, 2, [_q(1e9)])  # the helper's own earlier quarry fills its season
    pt = _join(m, o, h, o_tk, 2)
    _season(m, 0)
    assert o.n_wait_seasons == 0 and o.mh_own > 0  # its own share in season 0
    _season(m, 1)
    assert not pt.done and o.n_wait_seasons == 1 and h.n_wait_seasons == 0
    # a fixture run with help: no season without man-hours on any started site's open tasks (else it raises)
    from conftest import build_model
    m = build_model(fixture_cfg, seed=2)
    m.run()
    m.gather_results()
    assert m.finished and "addj_waiting_site_seasons" in m.diag_add7b
