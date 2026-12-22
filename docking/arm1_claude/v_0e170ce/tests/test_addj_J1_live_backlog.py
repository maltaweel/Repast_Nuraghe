"""Audit J1 (OP272): addendum j ("the helper's backlog_days includes its open help parts") with SCENARIOS 4.1
(acceptance logit term backlog_days(j) = sum over j's open tasks). In help runs the acceptance draw reads the helper's
LIVE backlog_days(): its own open tasks and every open help part it holds, including parts accepted earlier in the
same season (lintel asks before requests, earlier request rounds, earlier asks of the same round), not the
season-start snapshot. On 51f4f5a the draw read snap[j][5] (season start), so a part accepted in round 1 did not lower
the helper's acceptance of a second ask that season."""
import math

import pytest

from model import community as mc
from model import helptime as mht
from model.community import ACTIVE, Chunk, Task

HPD = 8.0


def _model(cfg, **ov):
    from conftest import build_model
    return build_model(cfg, seed=1, overrides={"cooperation.imitation": False, **ov})


def _site(m, idx, B, tasks):
    a = m.agents[idx]
    a.status, a.builders = ACTIVE, B
    a.tasks = list(tasks)
    for tk in a.tasks:
        tk.seq = m.world.next_seq()
        tk.tower_idx = 0
    m._active.add(idx)
    return a


def _q(amt):
    return Task("quarry", [Chunk("quarry", amt, disc=True, join=True)], 1.0)


def test_second_ask_reads_live_backlog_including_first_part(fixture_cfg, monkeypatch):
    """A helper accepts a large part (round 1); the second ask of the same season draws on the live backlog (own task
    + that part): the backlog passed to accept_prob equals backlog_days() after the first part, and the acceptance
    probability is lower than at the season-start snapshot."""
    m = _model(fixture_cfg)
    assert m.joint
    o1 = _site(m, 0, 2, [_q(6 * HPD * 30.0)])  # join of 4 hands: 4/6 = 30 days at 4 hands
    h = _site(m, 1, 4, [_q(4 * HPD * 10.0)])  # own open task: 10 days at 4 hands
    snap = m.snapshot()  # season start
    m.world.snap = snap
    b_snap = snap[h.idx][5]
    assert b_snap == pytest.approx(10.0)
    pt = mht.make_join_part(o1, h, o1.tasks[0], 4, 1.0, 0.0, mht.REQ, m.world.next_seq())  # round 1: accepted
    assert pt in h.held
    b_live = h.backlog_days()
    assert b_live == pytest.approx(10.0 + pt.remaining_h() / (4 * HPD)) and b_live == pytest.approx(40.0)
    seen = []
    orig = mc.mech.accept_prob

    def spy(p, tr, backlog, dk):
        pr = orig(p, tr, backlog, dk)
        seen.append((backlog, pr))
        return pr
    monkeypatch.setattr(mc.mech, "accept_prob", spy)
    h.consider(2, 1.0, snap[h.idx], 0, 0.0)  # round 2: a second owner asks the same helper
    assert len(seen) == 1
    backlog, pr = seen[0]
    assert backlog == pytest.approx(b_live)  # the live backlog, first part included (51f4f5a: b_snap)
    assert pr < orig(m.p, h.trust.get(2, m.p["cooperation"]["trust0"]), b_snap, 1.0)


def test_feast_acceptance_reads_live_backlog(fixture_cfg):
    """11.2 path (consider_feast): the logit backlog term is the live backlog (refused here, accepted on the snapshot)."""
    from model import wave3 as mw3
    m = _model(fixture_cfg)
    o1 = _site(m, 0, 2, [_q(6 * HPD * 30.0)])  # join of 4 hands: 4/6 = 30 days at 4 hands
    h = _site(m, 1, 4, [_q(4 * HPD * 10.0)])
    snap = m.snapshot()
    mht.make_join_part(o1, h, o1.tasks[0], 4, 1.0, 0.0, mht.REQ, m.world.next_seq())
    assert h.backlog_days() > snap[h.idx][5]

    class W3:
        feast = 0.0
        surplus_t = 0.0
        repairs = ()  # OP283: backlog_days reads the open repairs of a W3Site
    h.w3 = W3()
    m.agents[2].w3 = W3()
    c = m.p["cooperation"]
    tr = c["trust0"]

    def pr(bl):
        return 1.0 / (1.0 + math.exp(-(c["beta0"] + c["beta1"] * tr - c["beta2"] * bl - c["beta3"] * 1.0)))
    u = 0.5 * (pr(h.backlog_days()) + pr(snap[h.idx][5]))  # accepted on the snapshot backlog, refused on the live one

    class R:
        def random(self):
            return u
    h.rng = R()
    assert mw3.consider_feast(h, 2, 1.0, snap[h.idx]) is True  # direct call without backlog: the snapshot value
    acc, busy = h.consider(2, 1.0, snap[h.idx], 0, 0.0)
    assert (acc, busy) == (False, False)


def test_every_draw_of_a_help_run_reads_the_live_backlog(fixture_cfg, monkeypatch):
    """Model.step (requests on, several seasons): every logit draw gets the helper's backlog_days() at the moment of
    the draw (parts accepted earlier in the season and towers started this season included); some of them differ from
    the season-start snapshot, so the test discriminates."""
    m = _model(fixture_cfg)
    rec = []
    cur = {}
    orig_c, orig_ap = mc.Community.consider, mc.mech.accept_prob

    acc_season = {}  # helper -> asks it accepted earlier this season
    after_acc = []

    def consider(self, owner_idx, dist_km, snap_self, kind=0, walk_days=0.0):
        cur["live"], cur["snap"] = self.backlog_days(), snap_self[5]
        n = acc_season.get(self.idx, 0)
        if n:  # every part it accepted earlier this season (any round, this round included) is already held
            after_acc.append(n)
            assert sum(1 for pt in self.held if pt.kind in (mht.REQ, mht.TIE) and pt.seq > cur["seq0"]) == n
        acc, busy = orig_c(self, owner_idx, dist_km, snap_self, kind, walk_days)
        if acc:
            acc_season[self.idx] = n + 1
        return acc, busy

    def ap(p, tr, backlog, dk):
        rec.append((cur["live"], cur["snap"], backlog))
        return orig_ap(p, tr, backlog, dk)
    monkeypatch.setattr(mc.Community, "consider", consider)
    monkeypatch.setattr(mc.mech, "accept_prob", ap)
    for _ in range(12):
        acc_season.clear()
        cur["seq0"] = m.world.seq
        m.step()
    assert len(rec) >= 10
    assert all(b == live for live, _s, b in rec)
    assert sum(1 for live, s, _b in rec if abs(live - s) > 1e-9) >= 5
    assert after_acc  # some helper was asked again after an acceptance in the same season
