"""Wave 2 (D044): help mode handover, SCENARIOS.md 4.2 (and 3.5): the first accepting helper performs the whole
stage task on its own daily capacity at its own skill, MH = base x skill(helper) + extra; walk B_helper x
distance(helper, place) / return_walk_ms; on a relay the helper does leg 1, the owner leg 2 after it."""
import math

from wave2_helpers import build_tb_model



def _active(m, pick):
    for i, a in sorted(m.agents.items()):
        if pick(a):
            a.activate(0)
            m._active.add(i)
            snap = m.snapshot()
            m.world.snap = snap
            a.start_tower(snap)
            return a, snap
    raise AssertionError("no agent")


def _helper(m, a, B):
    """Another community as the helper (addendum j: its part is a task on its own pool, here its only work)."""
    h = next(x for i, x in sorted(m.agents.items()) if x is not a)
    h.builders = B
    return h


def _season(m, a, snap):
    from model import helptime as mht
    return mht.SeasonSim(m, 0, snap, [a.idx]).run()


def test_helper_does_whole_stage_owner_waits(fixture_cfg):
    """Addendum 2026-11-07j: the handed-over stage (setup, splits, base x skill(helper)) plus the helper's walk is a
    task of the helper on its own pool, done whole (was: a HelperSlot with booked days); the owner's next stage
    waits for it."""
    from model import helptime as mht
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1, overrides={"cooperation.imitation": False})
    a, snap = _active(m, lambda a: a.towers == 1 and a.faces[0]["C03"] < 3000)
    head = a.tasks[0]
    assert head.stage == "quarry"
    setup = sum(c.amt for c in head.chunks if c.label == "setup")
    hands, fh, walk_h = 60, 0.85, 0.4
    days = a.handover_days(head, hands, fh)
    assert math.isclose(days, (2500.0 * fh + setup) / (8 * hands))
    h = _helper(m, a, hands)
    pt = mht.make_handover_part(a, h, head, hands, fh, hands * walk_h, mht.REQ, m.world.next_seq())
    head.req_part = pt
    reps = _season(m, a, snap)
    # ADD-7b: the job report carries no credit; the stage credit won by the helper is a credit-only report
    (hh, o, stage, work, walk, credit), cr = reps
    assert cr == (h.idx, a.idx, "quarry", 0.0, 0.0, 1.0)
    # the helper did the whole quarry task: base x skill(helper) + setup; walk = B_helper x one-way travel
    assert (hh, stage) == (h.idx, "quarry") and math.isclose(work, 2500.0 * fh + setup) and credit == 0.0
    assert math.isclose(walk, hands * walk_h) and math.isclose(a.mh["helper_walk"], hands * walk_h)
    assert math.isclose(a.mh["quarry"], 2500.0 * fh) and math.isclose(a.mh["setup"], setup)
    assert math.isclose(a.mh_helpers, work + walk)
    # the helper's part took (walk + work) / (8 hands) days; the owner's dress waited for it, then the owner did
    # the rest of its single tower itself
    assert a.status == 2
    t_part = (hands * walk_h + 2500.0 * fh + setup) / (8 * hands)
    assert math.isclose(a._t_in_season, t_part + a.mh_own / (a.builders * 8), rel_tol=1e-9)
    assert a.skill["quarry"] == 0.0 and a.skill["dress"] == 1.0  # owner credit = the share it did itself


def test_relay_leg1_by_helper_leg2_by_owner_after(fixture_cfg):
    from model import helptime as mht
    from model.community import Chunk, Task
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1, overrides={"cooperation.imitation": False})
    a, snap = _active(m, lambda a: a.faces[0]["C03"] > 2000)
    # replan the tower with relay index 2 (f = 0.5) and put the transport task at the head
    a.used_faces.clear()
    a.tasks, _t = a.build_tasks_tb(0, 0, 2, 0, False)
    tr = next(t for t in a.tasks if t.stage == "transport")
    a.tasks = [tr, Task("build", [Chunk("lift", 1e12)], 1.0)]  # a tail: no tower ends in this test
    rch = tr.chunks[0]
    leg1, leg2 = rch.amt, rch.amt2
    hands = 100
    days = a.handover_days(tr, hands, 1.0)
    assert math.isclose(days, leg1 / (8 * hands))
    h = _helper(m, a, hands)
    pt = mht.make_handover_part(a, h, tr, hands, 1.0, 0.0, mht.REQ, m.world.next_seq())
    a.tower_tonnes = 1.0
    _season(m, a, snap)
    used = min(days, 90.0)
    assert math.isclose(pt.hours, used * 8 * hands)
    # the owner starts leg 2 only after the helper's leg 1 (addendum j: the helper's part is not cut at 90 days; it
    # stays with the helper into the next season)
    own_tr = sum(c.amt2 for c in tr.chunks if c.relay)
    assert math.isclose(a.mh_own, a.builders * 8 * (90 - used), rel_tol=1e-9, abs_tol=1e-9)
    if pt.done:  # leg 2 is the owner's first work after leg 1
        assert math.isclose(own_tr, max(0.0, leg2 - a.mh_own), abs_tol=1e-6)
    else:
        assert a.mh_own == 0.0 and math.isclose(own_tr, leg2)


def test_handover_runs_and_books_helpers(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=2, overrides={"time.start_rate": 1.0})
    m.run()
    rows, edges, trust = m.gather_results()
    assert edges, "no help in the fixture run"
    recv = sum(r["mh_by_helpers"] for r in rows)
    given = sum(r["mh_given"] for r in rows)
    assert math.isclose(recv, given, rel_tol=1e-9)  # booked as given by the helper
    assert all(r["mh_total"] >= r["mh_own"] - 1e-6 for r in rows)
    assert all(math.isclose(r["mh_total"], r["mh_own"] + r["mh_by_helpers"], rel_tol=1e-9) for r in rows)
