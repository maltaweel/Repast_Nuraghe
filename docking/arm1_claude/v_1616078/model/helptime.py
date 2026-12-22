"""Addendum 2026-11-07j: helper time (engine A; every help mode: requests by trust or along ties, join and
handover, levy, lintel helpers).

A community's daily capacity (B x hours_per_day) is ONE pool shared by its own tasks and every help part it has
accepted. Accepting reserves nothing. A help part is a task of the helper:
- join: the helper's share of the stage, f x MH plus its walk, f = h_eff / (B_owner + h_eff) per chunk the helper
  can join (h_eff = the hands it brings to that chunk: the hands cap per block and the food cap applied);
- handover: the whole stage (on a relay: leg 1) plus its walk;
- levy: f x MH with h_eff = the levied hands (share x B_j, capped), at factor 1, inside j's levy days;
- lintel: the helper's hands share of the lintel move plus its walk.
The helper performs the part on its own capacity whenever the stage's upstream allows (the owner's task is the head of
its chain), whether or not the owner works; the owner's next stage waits for all parts. Each instant, a community's
hands go to its open tasks (own head task and eligible help parts) in chain-stage order (quarry, dress, track,
transport/relay [lintel], build), then creation order; a help part takes at most its hands, the own task the rest.
An accepted part stays with its helper until done, across seasons, and is never asked again.
A repair (13, OP282) is a build-stage task of the community's own pool (key 4, created at its draw): no help, worked
by its own hands (all the hands left after the items before it), also by a finished or paused community.

The season is one event-driven fluid schedule over every community that owns or holds work (SeasonSim), so the
time a part is performed is the time it is performed in the helper's queue.
"""
from __future__ import annotations

import heapq
import math

EPS = 1e-12
TOL = 1e-9  # MH: a remainder below this is done (float residue of simultaneous completions)
STAGE_KEY = {"quarry": 0, "dress": 1, "track": 2, "transport": 3, "lintel": 3, "build": 4}
REQ, TIE, LEVY, LINTEL = 0, 1, 2, 3


class PChunk:
    """A chunk of a help part: amt in base units (discounted work at the part's factor), worked with `hands`."""
    __slots__ = ("label", "amt", "disc", "hands", "walk")

    def __init__(self, label, amt, disc, hands, walk=False):
        self.label, self.amt, self.disc, self.hands, self.walk = label, float(amt), disc, float(hands), walk


class HelpPart:
    """One accepted help part (a task of helper `idx` on the owner's stage task `task`)."""

    def __init__(self, idx, owner, task, kind, hands, factor, chunks, seq, handover=False):
        self.idx, self.owner, self.task, self.kind = idx, owner, task, kind
        self.stage = task.stage
        self.hands, self.factor, self.seq, self.handover = float(hands), float(factor), seq, handover
        self.chunks = [c for c in chunks if c.amt > TOL]
        self.hb = 0.0  # ADD-7b share: the helper's base of the discounted chunks split off
        self.ob = 0.0  # ... and the owner's base left on the same chunks
        self.hours = 0.0  # work hours performed (all seasons)
        self.walk_h = 0.0  # walk hours performed
        self.base = 0.0  # discounted base work performed
        self.s_work = 0.0  # this season (reports)
        self.s_walk = 0.0
        self.done = not self.chunks

    def key(self):
        return (STAGE_KEY.get(self.stage, 4), self.seq)

    def remaining_h(self):
        """Hours of work left (backlog_days): discounted chunks at the part's factor."""
        return sum(c.amt * (self.factor if c.disc else 1.0) for c in self.chunks)


def open_parts(task):
    return [pt for pt in task.parts if not pt.done]


def _attach(owner, helper, task, part):
    task.parts.append(part)
    if not part.done:
        helper.held.append(part)
    return part


def join_shares(task, B, hands):
    """[(chunk, h_eff, x)] of a join part: per joinable chunk h_eff = hands (relay leg 1) or min(hands, cap - B -
    hands already joined), x = h_eff / (B + h_eff) x the owner's remaining joinable amount (relay: leg 1 only)."""
    out = []
    for ch in task.chunks:
        if not ch.join or ch.amt <= TOL:
            continue
        h = float(hands) if ch.relay else float(min(hands, max(0.0, ch.cap - B - ch.hx)))
        if h <= 0:
            continue
        out.append((ch, h, h / (B + h) * ch.amt))
    return out


def join_mh(task, B, hands, fh):
    """Hours of a join part before it is made (an ask is valid only if > 0)."""
    return sum(x * (fh if ch.disc else 1.0) for ch, _h, x in join_shares(task, B, hands))


def make_join_part(owner, helper, task, hands, fh, walk_mh, kind, seq):
    """Join (4.2 join, addendum j): split f x MH of every joinable chunk off the owner's task; walk first (C14:
    hands x 2 x travel)."""
    B = owner.builders
    ch_out = [PChunk("helper_walk", walk_mh, False, hands, walk=True)]
    hb = ob = 0.0
    for ch, h, x in join_shares(task, B, hands):
        ch.amt -= x
        ch.hx += h
        ch_out.append(PChunk(ch.label, x, ch.disc, h))
        if ch.disc:
            hb += x
            ob += ch.amt
    task.chunks = [c for c in task.chunks if not c.done()]
    pt = HelpPart(helper.idx, owner.idx, task, kind, hands, fh, ch_out, seq)
    pt.hb, pt.ob = hb, ob
    return _attach(owner, helper, task, pt)


def make_handover_part(owner, helper, task, hands, fh, walk_mh, kind, seq):
    """Handover (4.2): the helper's part is the whole stage task (setup, splits, base at its skill; on a relay leg 1
    only, re-priced with the helper's tracks); the owner keeps relay leg 2 and the other transport chunks, done after
    leg 1 (task.wait_parts)."""
    if task.reprice is not None:
        from . import towerbase as mtb
        face, masses, ri, leg1_owner = task.reprice
        W = owner.world
        usable = helper.allies() | {helper.idx}
        l1 = mtb.transport_mh(owner.p, owner.d, face, masses, owner.builders, ri, W.tracks, usable)[0]
        if leg1_owner > 0:
            for ch in task.chunks:
                if ch.relay:
                    ch.amt *= l1 / leg1_owner
        task.reprice = None
    ch_out = [PChunk("helper_walk", walk_mh, False, hands, walk=True)]
    hb = 0.0
    for ch in task.chunks:
        if (task.stage == "transport" and not ch.relay) or ch.amt <= TOL:
            continue
        ch_out.append(PChunk(ch.label, ch.amt, ch.disc, hands))
        if ch.disc:
            hb += ch.amt
        ch.amt = 0.0
    task.chunks = [c for c in task.chunks if not c.done()]
    task.wait_parts = True
    pt = HelpPart(helper.idx, owner.idx, task, kind, hands, fh, ch_out, seq, handover=True)
    pt.hb = hb
    return _attach(owner, helper, task, pt)


def make_levy_part(owner, helper, task, hands, seq):
    """Levy (15.1): j's levied party (share x B_j hands, capped per chunk by cap - B - hands already joined) takes
    lh / (B + lh) of the owner's remaining joinable quarry / dress / build work, at factor 1 (no skill, no credit,
    no walk)."""
    B = owner.builders
    ch_out = []
    for ch in task.chunks:
        if not ch.join or ch.relay or ch.amt <= TOL:
            continue
        h = float(min(hands, max(0.0, ch.cap - B - ch.hx)))
        if h <= 0:
            continue
        x = h / (B + h) * ch.amt
        ch.amt -= x
        ch.hx += h
        ch_out.append(PChunk(ch.label, x, False, h))
    if not ch_out:
        return None
    task.chunks = [c for c in task.chunks if not c.done()]
    pt = HelpPart(helper.idx, owner.idx, task, LEVY, hands, 1.0, ch_out, seq)
    return _attach(owner, helper, task, pt)


def make_lintel_part(owner, helper, task, hands, share, walk_mh, seq):
    """Lintel (14.10): the helper's hands share of the move plus its one-way walk to the face-0 quarry."""
    ch_out = [PChunk("lintel", walk_mh, False, hands, walk=True), PChunk("lintel", share, False, hands)]
    pt = HelpPart(helper.idx, owner.idx, task, LINTEL, hands, 1.0, ch_out, seq)
    return _attach(owner, helper, task, pt)


# =========================================================================== the season (event-driven)
class _M:
    """Per-community state of the season simulation."""
    __slots__ = ("a", "t", "alloc", "ver", "site_mh", "lvn")

    def __init__(self, a, t0):
        self.a, self.t, self.alloc, self.ver, self.site_mh, self.lvn = a, t0, [], 0, 0.0, 0


class _E:
    """One allocation entry: `hands` of community a on chunk ch (own task or help part) from time t0."""
    __slots__ = ("own", "obj", "ch", "hands", "rate", "seg2", "master", "t_fin", "fac")

    def __init__(self, own, obj, ch, hands, rate, seg2, master, t_fin, fac):
        self.own, self.obj, self.ch, self.hands, self.rate = own, obj, ch, hands, rate
        self.seg2, self.master, self.t_fin, self.fac = seg2, master, t_fin, fac


class SeasonSim:
    """One season of every community that owns or holds work, as one fluid schedule (addendum j)."""

    def __init__(self, model, season, snap, act):
        self.m = model
        self.p = model.p
        self.W = model.world
        self.season, self.snap = season, snap
        self.hpd = float(self.p["time"]["hours_per_day"])
        self.sd = float(self.p["time"]["season_days"])
        self.t_abs0 = season * self.sd
        self.levy = self.W.levy
        self.masons = self.W.masons
        self.act = list(act)
        self.mem = {}
        self.heap = []
        self.pending = set()
        self._now = 0.0
        self.parts_seen = set()
        from . import wave3 as mw3
        self.mw3 = mw3
        agents = model.agents
        ids = set(act)
        for a in agents.values():
            if a.held or (a.w3 is not None and a.w3.repairs):  # OP282: repairs are pool work of any status
                ids.add(a.idx)
        for i in sorted(ids):
            self._join(agents[i], 0.0)

    # ------------------------------------------------------------------ members
    def _join(self, a, T):
        """Add a community (its repairs are tasks of its pool, OP282: no capacity is set aside before the season)."""
        ms = _M(a, T)
        self.mem[a.idx] = ms
        self.pending.add(a.idx)
        return ms

    def _ms(self, i):
        ms = self.mem.get(i)
        if ms is None:
            ms = self._join(self.m.agents[i], self._now)
        return ms

    # ------------------------------------------------------------------ eligibility
    def _ready_rel(self, task):
        r = task.ready_abs
        return None if r is None else r - self.t_abs0

    def _head_open(self, a, task, T):
        """The stage task can be worked at T (upstream done, gates open)."""
        if task.blocked:
            return False
        r = self._ready_rel(task)
        return r is None or r <= T + EPS

    def _part_ok(self, pt, T):
        o = self.m.agents[pt.owner]
        if not o.tasks or o.tasks[0] is not pt.task or not self._head_open(o, pt.task, T):
            return False
        if pt.kind == LEVY and self.levy.left(pt.idx) <= EPS:
            return False
        return True

    # ------------------------------------------------------------------ allocation
    def _recompute(self, ms, T):
        from .community import ACTIVE
        a = ms.a
        T = max(T, ms.t)
        ms.alloc = []
        ms.ver += 1
        hpd = self.hpd
        nxt = math.inf
        items = []
        if a.status == ACTIVE and a.tasks:
            head = a.tasks[0]
            if head.mason_request:
                head.mason_request = False
                self.masons.request(a, head, self.t_abs0 + T)
            if self._head_open(a, head, T):
                if self.levy is not None and head.levy_part is None and head.stage in ("quarry", "dress", "build"):
                    self._levy(a, head, T)
                if head.chunks and not (head.wait_parts and open_parts(head)):
                    items.append(((STAGE_KEY.get(head.stage, 4), head.seq), True, head))
            else:
                r = self._ready_rel(head)
                if r is not None and not head.blocked and r > T:
                    nxt = min(nxt, r)  # the master arrives (15.2): the task and its parts open then
        for pt in a.held:
            if not pt.done and self._part_ok(pt, T):
                items.append((pt.key(), False, pt))
        if a.w3 is not None and a.w3.repairs:  # OP282: the open repair tasks (build, creation order; no help)
            a.w3.repairs[:] = [r for r in a.w3.repairs if r.amt > TOL]
            for r in a.w3.repairs:
                items.append((r.key(), None, r))
        items.sort(key=lambda x: x[0])
        avail = float(a.builders)
        lvn = 0
        for _k, own, obj in items:
            if own is None:  # a repair: the community's hands left, factor 1
                h = avail
                if h <= 0:
                    continue
                avail = 0.0
                rate = hpd * h
                e = _E(None, obj, None, h, rate, False, 0.0, T + obj.amt / rate, 1.0)
            elif own:
                master = 1.0 if (obj.gate == "mason" and obj.ready_abs is not None) else 0.0
                h = avail
                if h <= 0 and master <= 0:
                    continue
                avail = 0.0
                ch = obj.chunks[0]
                if ch.relay:
                    seg2 = ch.amt2 > EPS
                    rate = hpd * h
                    rem = ch.amt2 if seg2 else ch.amt
                    fac = 1.0
                    master = 0.0
                else:
                    seg2 = False
                    fac = obj.factor if ch.disc else 1.0
                    rate = hpd * (h / fac + master)
                    rem = ch.amt
                if rate <= 0:
                    continue
                e = _E(True, obj, ch, h, rate, seg2, master, T + rem / rate, fac)
            else:
                ch = obj.chunks[0]
                h = min(avail, ch.hands)
                if h <= 0:
                    continue
                avail -= h
                fac = obj.factor if ch.disc else 1.0
                rate = hpd * h / fac
                e = _E(False, obj, ch, h, rate, False, 0.0, T + ch.amt / rate, fac)
                if obj.kind == LEVY:
                    lvn += 1
            ms.alloc.append(e)
            nxt = min(nxt, e.t_fin)
        ms.lvn = lvn
        if lvn:
            nxt = min(nxt, T + self.levy.left(a.idx) / lvn)  # j's levy days run out (ADD-4 S2)
        ms.t = T
        if nxt < self.sd:
            heapq.heappush(self.heap, (nxt, a.idx, ms.ver))

    def _levy(self, a, task, T):
        """15.1: one levied community per task (the first on the seat's list with levy days left this season; tried
        again in a later season if none has days left); its part is a task of j (addendum j)."""
        s = self.levy.slot(a, task)
        if s is None:
            return
        j = self.m.agents[s.j]
        pt = make_levy_part(a, j, task, s.hands, self.W.next_seq())
        task.levy_part = pt if pt is not None else False
        if pt is not None:
            self._ms(j.idx)
            self.pending.add(j.idx)

    # ------------------------------------------------------------------ advancing time
    def _advance(self, ms, T):
        dt = T - ms.t
        if dt <= 0:
            return
        hpd = self.hpd
        for e in ms.alloc:
            ch = e.ch
            fin = T >= e.t_fin
            if e.own is None:  # a repair (13): mh_repair_done only (not mh_total); MH on the site's open task
                r = e.obj
                work = r.amt if (fin or r.amt - e.rate * dt <= TOL) else e.rate * dt
                r.amt -= work
                if fin or r.amt <= TOL:
                    r.amt = 0.0
                ms.a.w3.mh_repair_done += work
                ms.site_mh += work
            elif e.own:
                task = e.obj
                a = ms.a
                if ch.relay:
                    if e.seg2:
                        ch.amt2 = 0.0 if fin or ch.amt2 - e.rate * dt <= TOL else ch.amt2 - e.rate * dt
                    else:
                        ch.amt = 0.0 if fin or ch.amt - e.rate * dt <= TOL else ch.amt - e.rate * dt
                else:
                    ch.amt = 0.0 if fin or ch.amt - e.rate * dt <= TOL else ch.amt - e.rate * dt
                own_h = hpd * e.hands * dt
                self._own_hours(a, task, ch.label, own_h)
                ms.site_mh += own_h
                if e.master > 0:
                    mv = hpd * e.master * dt
                    a.mh[ch.label] += mv
                    a.mh_helpers += mv
                    a.tower_all_h += mv
                    a.w3.mh_master += mv
                    self.mw3.charge(a, mv)
                    ms.site_mh += mv
            else:
                pt = e.obj
                work = ch.amt if (fin or ch.amt - e.rate * dt <= TOL) else e.rate * dt
                ch.amt -= work
                if fin or ch.amt <= TOL:
                    ch.amt = 0.0
                hrs = hpd * e.hands * dt
                self._part_hours(pt, ch, hrs, work, dt)
        ms.t = T

    def _own_hours(self, a, task, label, h):
        a.mh[label] += h
        a.mh_own += h
        a.tower_own_h += h
        a.tower_all_h += h
        if a.w3 is not None:
            self.mw3.charge(a, h)

    def _part_hours(self, pt, ch, h, work, dt):
        o = self.m.agents[pt.owner]
        b = self.m.agents[pt.idx]
        for k in (pt.owner, pt.idx):  # MH on the open tasks of the owner (its stage) and of the helper (its part)
            kms = self.mem.get(k)
            if kms is not None:
                kms.site_mh += h
        self.parts_seen.add(pt)
        w3 = o.w3 is not None
        if pt.kind == LEVY:
            o.mh[ch.label] += h
            o.mh_helpers += h
            o.tower_all_h += h
            o.w3.mh_levy += h
            self.mw3.charge(o, h)
            self.levy.book(o, _LevyRef(pt.idx), pt.stage, h, dt)
            return
        if pt.kind == LINTEL:
            o.mh["lintel"] += h
            o.mh_helpers += h
            if ch.walk:
                o.edges[(pt.idx, "transport", "walk")] += h
                b.mh_given["helper_walk"] += h
            else:
                o.tower_all_h += h
                o.edges[(pt.idx, "transport", "work")] += h
                b.mh_given["transport"] += h
            if w3:
                self.mw3.charge(o, h, pt.task)
            return
        if ch.walk:  # C14 / 4.2: the helper's walk, charged to the owner (helper_walk), booked as given
            o.mh["helper_walk"] += h
            o.mh_helpers += h
            o.tower_charged(h, pt.task)
            pt.walk_h += h
            pt.s_walk += h
            return
        o.mh[ch.label] += h
        o.mh_helpers += h
        o.tower_all_h += h
        if w3:
            self.mw3.charge(o, h)
        pt.hours += h
        pt.s_work += h
        if ch.disc:
            pt.base += work

    # ------------------------------------------------------------------ events
    def _settle(self, a, T):
        """Complete the owner's head tasks whose own chunks and parts are all done (next stage starts)."""
        from .community import ACTIVE
        while a.status == ACTIVE and a.tasks:
            head = a.tasks[0]
            if head.chunks or open_parts(head):
                return
            a.tasks.pop(0)
            self._task_done(a, head, T)
            for pt in (a.tasks[0].parts if a.tasks else ()):
                if not pt.done:
                    self.pending.add(pt.idx)
            self.pending.add(a.idx)

    def _task_done(self, a, task, T):
        a.task_done_credit(task)  # ADD-7b: one credit per stage task (owner or one helper)
        if a.w3 is None:
            if not a.tasks:
                a._t_in_season = T
                a.finish_tower(self.season, self.snap)
            return
        t_abs = self.t_abs0 + T
        W = self.W
        if task.mason_lower and a.tasks and a.tasks[0].gate == "mason":
            W.masons.request(a, a.tasks[0], t_abs)
        if not a.tasks:
            a._t_in_season = T
            if W.masons is not None and a.w3.master is not None:
                W.masons.release(a, t_abs)
            self.mw3.finish_tower(a, self.season, self.snap, t_abs)

    def _event(self, T, ms):
        self._advance(ms, T)
        owners = []
        for e in ms.alloc:
            ch = e.ch
            if e.own is None:
                if e.obj.amt <= 0.0 and e.obj in ms.a.w3.repairs:
                    ms.a.w3.repairs.remove(e.obj)
            elif e.own:
                task = e.obj
                if ch.done() and task.chunks and task.chunks[0] is ch:
                    task.chunks.pop(0)
                    owners.append(ms.a)
            else:
                pt = e.obj
                if ch.amt <= TOL and pt.chunks and pt.chunks[0] is ch:
                    pt.chunks.pop(0)
                    if not pt.chunks:
                        pt.done = True
                        self.m.agents[pt.idx].held.remove(pt)
                        owners.append(self.m.agents[pt.owner])
        self.pending.add(ms.a.idx)
        for o in owners:
            self._advance(self._ms(o.idx), T)
            self.pending.add(o.idx)  # e.g. a handover owner's leg 2 may start
            self._settle(o, T)
        a = ms.a  # a master arrived / levy days ran out: the head's helpers are recomputed too
        if a.tasks:
            for pt in a.tasks[0].parts:
                if not pt.done:
                    self.pending.add(pt.idx)
        self._flush(T)

    def _flush(self, T):
        while self.pending:
            i = min(self.pending)
            self.pending.discard(i)
            ms = self._ms(i)
            self._advance(ms, T)
            self._recompute(ms, T)

    def _on_assign(self, a):
        """15.2: a master was assigned to a's vault (ready_abs set): recompute a and its helpers."""
        if a.idx in self.mem:
            self._advance(self.mem[a.idx], self._now)
        self._ms(a.idx)
        self.pending.add(a.idx)

    # ------------------------------------------------------------------ run
    def run(self):
        """Simulate the season; returns the helper reports [(helper, owner, stage, work, walk, credit)]."""
        if self.masons is not None:
            self.masons.on_assign = self._on_assign
        try:
            self._now = 0.0
            self._flush(0.0)
            while self.heap:
                T, i, v = heapq.heappop(self.heap)
                ms = self.mem[i]
                if v != ms.ver:
                    continue
                self._now = T
                self._event(T, ms)
            self._now = self.sd
            for i in sorted(self.mem):
                self._advance(self.mem[i], self.sd)
        finally:
            if self.masons is not None:
                self.masons.on_assign = None
        self._check_progress()
        return self._reports()

    def _check_progress(self):
        """Addendum j: "in every season, every started, unfinished site must have positive man-hours performed on
        its open tasks". Its open tasks are its own (worked by itself, its helpers, a levied party or a master;
        repairs, 13) and the help parts it holds ("its open tasks (own and help)"). A repair is the community's own
        open task (OP282: a build-stage task of its pool), so its hours count for an owner as before OP282 (they
        stay outside mh_total, in mh_repair_done); they are counted when worked, in the pool order. A site waiting
        at a gate the spec makes it wait at (a lintel without hands, 14.10; a vault waiting for its master, 15.2) is
        not counted.
        The chain-stage-then-creation order lets an owner whose own share is done wait a whole season for a part
        queued behind its helper's earlier work (MODEL_CHOICES C91): such a site-season is counted
        (Community.n_wait_seasons, diag_add7b.json), not raised. A season in which NO started, unfinished site's open
        tasks get any man-hour (a deadlock such as R151's) raises."""
        from .community import ACTIVE
        under_way, any_mh = [], False
        for i in self.act:
            a = self.m.agents[i]
            if a.status != ACTIVE:
                any_mh = True  # it finished its last tower this season
                continue
            ms = self.mem[i]
            if ms.site_mh > 0:
                any_mh = True
                continue
            head = a.tasks[0] if a.tasks else None
            if head is not None and (head.blocked or (head.ready_abs is not None
                                                      and head.ready_abs - self.t_abs0 >= self.sd - EPS)):
                continue
            a.n_wait_seasons += 1
            under_way.append(a)
        if under_way and not any_mh:
            raise RuntimeError(f"addendum j: no started, unfinished site had man-hours on its open tasks in season "
                               f"{self.season} ({len(under_way)} sites, e.g. {under_way[0].UID}): deadlock")

    def _reports(self):
        reps = []
        for pt in sorted(self.parts_seen, key=lambda x: (x.owner, x.seq)):
            if pt.kind not in (REQ, TIE) or (pt.s_work <= 0 and pt.s_walk <= 0):
                continue
            o = self.m.agents[pt.owner]
            o.edges[(pt.idx, pt.stage, "work")] += pt.s_work
            o.edges[(pt.idx, pt.stage, "walk")] += pt.s_walk
            o.n_help_recv += 1
            if pt.stage == "transport":  # ADD-4 S1: a helper hauled relay leg 1
                o.relay_made.add(pt.task.tower_idx)
            reps.append((pt.idx, pt.owner, pt.stage, pt.s_work, pt.s_walk, 0.0))
            pt.s_work = pt.s_walk = 0.0
        for i in sorted(self.mem):
            a = self.mem[i].a
            for (h, stage) in a.credit_out:
                reps.append((h, a.idx, stage, 0.0, 0.0, 1.0))
            a.credit_out = []
        return reps


class _LevyRef:
    """Levy.book takes the levied community from s.j."""
    __slots__ = ("j",)

    def __init__(self, j):
        self.j = j
