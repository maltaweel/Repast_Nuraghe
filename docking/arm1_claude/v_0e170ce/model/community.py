"""The Community agent: one nuraghe's community (work party), its towers, tasks and strategy learning.

Work inside a season is a fluid (continuous-time) schedule in days: a task's work is consumed at
hours_per_day x hands per day (divided by the worker's learning/skill factor for discountable work).

OP085 fix round (D055): one learner for the headline and the tower base (SCENARIOS.md 4.1: dimensions face, req_quarry,
req_dress, req_build, relay [, track]; random tie-break; reward and priors per tonne; non-face dimensions start at 0);
help is asked per task (every joinable task the owner reaches in the season), helpers may take several jobs a season;
task chain quarry -> dress -> transport -> build (SCENARIOS.md 3); build / lift in course chunks with a hands cap per
block of the course (PARAMETERS.md 156); the site rule of PARAMETERS.md 19-22 for every face (model/inputs.py).
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from repast4py import core

from . import mechanisms as mech
from . import networks as mnet
from . import helptime as mht
from . import towerbase as mtb
from . import wave3 as mw3

WAITING, ACTIVE, DONE = 0, 1, 2
STAGE_REQ = {"quarry": 0, "dress": 1, "build": 2}  # index of the req_<stage> dimension (4.1)
STAGE_SKILL_IDX = {"quarry": 2, "dress": 3, "build": 4}  # skill of the stage in the season snapshot
LABELS = ("quarry", "dress", "transport", "build", "lift", "setup", "split", "helper_walk")
EPS = 1e-12


class Chunk:
    __slots__ = ("label", "amt", "amt2", "disc", "join", "cap", "relay", "hx")

    def __init__(self, label, amt, disc=False, join=False, cap=math.inf, relay=False, amt2=0.0):
        self.label, self.amt, self.amt2 = label, float(amt), float(amt2)
        self.disc, self.join, self.cap, self.relay = disc, join, cap, relay
        self.hx = 0.0  # addendum j: hands of the help parts split off this chunk (the hands cap counts them)

    def done(self):
        return self.amt <= EPS and self.amt2 <= EPS


class Task:
    # wave 3 (D049) defaults: gates (lintel 14.10, vault waiting for a master 15.2), split build credit, levy slot
    gate = None
    blocked = False
    skill_credit = True
    helper_credit = True
    ready_abs = None
    mason_request = False
    mason_lower = False
    levy = None
    lintel = None
    slot = None  # dry runs only (help_days / run_tasks with a HelperSlot); the model attaches HelpParts (addendum j)
    tower_idx = None  # the tower (or unit) the task belongs to (O27 charged MH per tower)
    seq = 0  # addendum j: creation order (World.next_seq) among a community's open tasks of one stage
    wait_parts = False  # addendum j / 4.2 handover: the owner's remaining chunks (relay leg 2) wait for the parts
    levy_part = None  # addendum j / 15.1: the task's levy part (False: none possible), chosen once
    req_part = None  # addendum j: the task's accepted request part (never asked again)

    def __init__(self, stage, chunks, factor):
        self.stage = stage
        self.chunks = [c for c in chunks if not c.done()]
        self.factor = factor
        self.base_disc = sum(c.amt for c in self.chunks if c.disc)
        self.helped_base = 0.0  # handover (4.2): base work a helper did (reporting only since ADD-7b)
        self.parts = []  # addendum j: every help part split off this task (open and done; ADD-7b credit)
        self.reprice = None  # tower base with tracks: (face, masses, relay idx) to price leg 1 with a helper's tracks

    def clone(self):
        t = Task.__new__(Task)
        t.stage, t.factor, t.base_disc = self.stage, self.factor, self.base_disc
        t.helped_base, t.reprice = self.helped_base, self.reprice
        t.parts = []
        t.chunks = [Chunk(c.label, c.amt, c.disc, c.join, c.cap, c.relay, c.amt2) for c in self.chunks]
        return t


class HelperSlot:
    """A helper joined to a task in a dry run (help_days / run_tasks utilities). Addendum j: the model itself no
    longer joins helpers this way; accepted help is a HelpPart (model/helptime.py), a task of the helper."""

    def __init__(self, idx, hands, factor, days, task):
        self.idx, self.hands, self.factor, self.days, self.task = idx, hands, factor, days, task
        self.kind = 0  # 0 = asked by the R_m rule (trust logit), 1 = along a network tie (section 7)
        self.used = 0.0
        self.hours = 0.0
        self.base = 0.0
        self.walk_h = 0.0
        self.handover = False  # 4.2: the helper performs the whole task alone when the owner reaches it
        self.dh = 0.0  # ADD-7b: helper MH on discounted chunks (hands actually applied x hours)
        self.oh = 0.0  # ADD-7b: owner MH (B_owner x hours) over the same joined time
        self.ran = False


class ReqState:
    """OP085 O3: the asks of one task this season (up to max_asks candidates in turn; the first that accepts helps)."""
    __slots__ = ("task", "stage", "t0", "cands", "asked", "done", "cur")

    def __init__(self, task, stage, t0, cands):
        self.task, self.stage, self.t0, self.cands = task, stage, t0, cands
        self.asked = 0
        self.done = False
        self.cur = None  # (j, hands, fh, th, dreq, kind) of the pending ask


def run_tasks(tasks, builders, hpd, days, helper=None, on_task_done=None, on_hours=None, clock=None):
    """Consume work from the task list for `days` days. Mutates tasks (completed tasks are popped).
    Addendum j: the model runs this only for communities with no help (no request / levy / lintel switch on); help
    runs use helptime.SeasonSim. The helper of a task is task.slot (or `helper` when helper.task is that task, for dry runs).
    Stops before a task whose handover helper has not run yet (4.2: the owner's execute_season runs it).
    on_hours(label, own_hours, helper_hours); on_task_done(task). Returns days used.
    clock (optional one-element list): set to the days used so far just before each on_task_done call."""
    t = 0.0
    while t < days - EPS and tasks:
        task = tasks[0]
        if not task.chunks:
            tasks.pop(0)
            if on_task_done:
                if clock is not None:
                    clock[0] = t
                on_task_done(task)
            continue
        hs = task.slot if task.slot is not None else (helper if helper is not None and helper.task is task else None)
        if hs is not None and hs.handover and not hs.ran:
            break
        ch = task.chunks[0]
        fo = task.factor if ch.disc else 1.0
        hh = 0.0
        if hs is not None and ch.join and hs.used < hs.days - EPS:
            hh = float(hs.hands) if ch.relay else float(min(hs.hands, max(0.0, ch.cap - builders)))
        fh = hs.factor if (hh > 0 and ch.disc) else 1.0
        left = days - t
        hleft = (hs.days - hs.used) if hh > 0 else math.inf
        if not ch.relay:
            rate = hpd * (builders / fo + hh / fh)
            t_fin = ch.amt / rate
            dt = min(t_fin, left, hleft)
            if dt >= t_fin:
                ch.amt = 0.0
            else:
                ch.amt -= rate * dt
            own_h, hel_h = hpd * builders * dt, hpd * hh * dt
        else:  # relay: helper hauls leg 1, owner leg 2 then joins leg 1
            ro, rh = hpd * builders, hpd * hh
            if ch.amt2 > EPS:
                t_o = ch.amt2 / ro
                t_h = ch.amt / rh if rh > 0 and ch.amt > EPS else math.inf
                dt = min(t_o, t_h, left, hleft)
                ch.amt2 = 0.0 if dt >= t_o else ch.amt2 - ro * dt
                if rh > 0 and ch.amt > EPS:
                    ch.amt = 0.0 if dt >= t_h else ch.amt - rh * dt
                    hel_h = rh * dt
                else:
                    hel_h = 0.0
                own_h = ro * dt
            else:
                t_fin = ch.amt / (ro + rh)
                dt = min(t_fin, left, hleft)
                ch.amt = 0.0 if dt >= t_fin else ch.amt - (ro + rh) * dt
                own_h, hel_h = ro * dt, rh * dt
        if hel_h > 0:
            hs.used += dt
            hs.hours += hel_h
            if ch.disc:
                hs.base += hel_h / fh
                hs.dh += hel_h  # ADD-7b: helper and owner hours while the helper is joined (hands share f)
                hs.oh += own_h
        if on_hours:
            on_hours(ch.label, own_h, hel_h)
        t += dt
        if ch.done():
            task.chunks.pop(0)
            if not task.chunks:
                tasks.pop(0)
                if on_task_done:
                    if clock is not None:
                        clock[0] = t
                    on_task_done(task)
    return t


def help_days(task, builders, hpd, hands, fh, horizon, max_days):
    """Days a fresh helper (hands, skill factor fh, at most max_days) works on `task` within `horizon` days when the
    owner works alongside from day 0: run_tasks on a copy of the task, computed without copying (same arithmetic)."""
    t, used = 0.0, 0.0
    for ch in task.chunks:
        amt, amt2 = ch.amt, ch.amt2
        fo = task.factor if ch.disc else 1.0
        while t < horizon - EPS and not (amt <= EPS and amt2 <= EPS):
            hh = 0.0
            if ch.join and used < max_days - EPS:
                hh = float(hands) if ch.relay else float(min(hands, max(0.0, ch.cap - builders)))
            f_h = fh if (hh > 0 and ch.disc) else 1.0
            left = horizon - t
            hleft = (max_days - used) if hh > 0 else math.inf
            if not ch.relay:
                rate = hpd * (builders / fo + hh / f_h)
                t_fin = amt / rate
                dt = min(t_fin, left, hleft)
                amt = 0.0 if dt >= t_fin else amt - rate * dt
                hel = hh * dt
            else:
                ro, rh = hpd * builders, hpd * hh
                if amt2 > EPS:
                    t_o = amt2 / ro
                    t_h = amt / rh if rh > 0 and amt > EPS else math.inf
                    dt = min(t_o, t_h, left, hleft)
                    amt2 = 0.0 if dt >= t_o else amt2 - ro * dt
                    if rh > 0 and amt > EPS:
                        amt = 0.0 if dt >= t_h else amt - rh * dt
                        hel = rh * dt
                    else:
                        hel = 0.0
                else:
                    t_fin = amt / (ro + rh)
                    dt = min(t_fin, left, hleft)
                    amt = 0.0 if dt >= t_fin else amt - (ro + rh) * dt
                    hel = rh * dt
            if hel > 0:
                used += dt
            t += dt
        if t >= horizon - EPS:
            break
    return used


def course_chunks(p, d, build_mh, lift_k, n, factor_scale=1.0, cap_n=None, merged=False):
    """OP085 O4 (PARAMETERS.md 156 join_hands_per_block build 6 'per course, 16 courses'): walling and lifting laid
    course by course; course k holds n x w_k pieces (w = course mass shares) and takes at most build x n x w_k hands
    (owner + helper). build_mh: walling MH of the tower (split by w_k); lift_k: lift MH per course."""
    w = d["course_mass_shares"]
    jh = p["cooperation"]["join_hands_per_block"]["build"]
    nn = n if cap_n is None else cap_n
    if merged:  # a priori estimates (face priors): the same work in two chunks
        cap = jh * nn * float(w.max())
        return [Chunk("build", build_mh * factor_scale, True, True, cap),
                Chunk("lift", float(np.sum(lift_k)) * factor_scale, False, True, cap)]
    caps = (jh * nn * w).tolist()
    bm = (build_mh * w * factor_scale).tolist()
    lm = (np.asarray(lift_k, dtype=float) * factor_scale).tolist()
    out = []
    for cap, b, li in zip(caps, bm, lm):
        out.append(Chunk("build", b, True, True, cap))
        out.append(Chunk("lift", li, False, True, cap))
    return out


def lift_by_course(p, d, rule, n, total=None):
    """Lift MH per course of n pieces: n x w_k x per-piece rate of course k (the headline stair / lever rule); a
    switch's total (graded, ramp, override) is spread over the courses by the same shares (C78)."""
    w = d["course_mass_shares"]
    rates = mech.lift_course_rates(p, d, "lever" if rule == "lever" else "stair")
    per = n * w * rates
    if total is None:
        return per
    s = float(per.sum())
    return total * (per / s) if s > 0 else total * w


class Community(core.Agent):
    TYPE = 0

    def __init__(self, idx, rank, site, faces, neighbours, p, d, seed):
        super().__init__(id=idx, type=Community.TYPE, rank=rank)
        self.idx = idx
        self.p, self.d, self.seed = p, d, seed
        self.UID = site["UID"]
        self.uidn = int(site["uid_int"])
        self.towers = int(site["TWR_N"])
        self.site_type = site["TYPE"]
        self.twr_fill = int(site["TWR_FILL"])
        self.x, self.y = float(site["x"]), float(site["y"])
        self.cohort = int(site["cohort"])
        self.faces = faces
        self.face_log = []  # reporting only: (tower, mode, face_id, rank, relay_idx) per committed tower
        self.neighbours = neighbours  # [(idx_b, dist_km, travel_h)] sorted by idx_b
        land = [f for f in faces if f["mode"] == "land"]
        self.site_cls = (land[0] if land else faces[0])["cls"]  # the site's stone (O1: rank-0 land face)
        self.mf_site = mech.mass_factor(p, self.site_cls)
        # site stream: residents draw, then blocks. The blocks are drawn when first needed (activation) by
        # replaying the stream, and freed when the nuraghe is done (C37: same values, less memory).
        rng = mech.site_stream(p, seed, self.uidn)
        self.residents_draw = mech.first_site_draw(rng, p, self.towers)  # residents, or U of the tower formula
        self._site_rng = rng  # continues with the block draws when the blocks are first needed
        self._blk = None
        self._tm = {}  # C38: block masses per tower (views of the block array)
        if p["work_party"].get("builders_rule") == "tower_formula":  # SCENARIOS.md 3.2 (C41)
            self.builders = mech.tower_formula_builders(p, self.towers, self.residents_draw)
            self.residents = float(self.builders)
        else:
            self.residents = self.residents_draw
            self.builders = mech.builders_from_residents(p, self.residents)
        self.builders0 = self.builders  # OP085 R4: the drawn party (reported), whatever an addition crew does later
        # wave 2 (D044)
        self.tb = mech.tower_base(p)
        self.handover = p["cooperation"]["help_mode"] == "handover"
        self.world = None  # set by Model: coordinates, season snapshot, tracks, opened faces, network ties
        self.qd = None  # Q arrays per strategy dimension (SCENARIOS.md 4.1)
        self.dims = None
        self.choice = None
        self.req = (1, 1, 1)
        ff = p["cooperation"].get("fixed_quarry_face")
        self.fixed_face = None if ff is None else int(ff)
        self.near = mech.near_site(p, faces)  # ADD-1: always face 0, no face draws
        self.rng = mech.decision_stream(p, seed, self.uidn)
        self.defector = False
        # wave 3 (D049): switch state (None = no switch), block-target factor, towers + extra units, staged limit
        self.w3 = None
        self.vf_blocks = 1.0
        self.n_build = self.towers
        self.tower_limit = self.towers
        self.food_hands_cap = None
        self.addition_party = None  # OP085 O30: staged site's addition crew, applied when its additions start
        self._resume = False
        self.status = WAITING
        self.start_season = -1
        self.finish_season = -1
        self.finish_t = -1.0  # days into finish_season at which the last tower was completed (C33)
        self.tonnes = 0.0  # tonnes of stone of all committed towers (section 22)
        self._t_in_season = -1.0
        self.tower = 0
        self.tasks = []
        self.skill = {s: 0.0 for s in mech.STAGES_SKILL}
        self.trust = {}
        self.helped = set()  # communities this one has helped (for delta_down)
        self.used_faces = set()
        self.n_relay = 1 + len(p["cooperation"]["relay_fractions"])
        self.q_face = None
        self.strategy = None  # (face index, relay index) of the current tower
        self.last_cost_t = -1.0
        self.last_strat = (-1, "", -1)
        self.tower_own_h = 0.0
        self.tower_all_h = 0.0
        self.tower_est = 0.0
        # season state (O3: several helped tasks per owner). Addendum j: accepting reserves no days; the accepted
        # help parts this community performs (own capacity, any season until done) are in `held`
        self.held = []  # [HelpPart] open help parts held as helper
        self.req_states = []  # [ReqState] asks of this season (owner)
        self.credit_out = []  # ADD-7b: (helper idx, stage) credits of stage tasks completed this season
        self.n_multi_helper = defaultdict(int)  # ADD-7b diagnostic: completed credited tasks with > 1 helper
        self.n_hov_remainder = defaultdict(int)  # ADD-7b diag (always 0 since addendum j: a part is done whole)
        self.n_wait_seasons = 0  # addendum j diag: seasons started and unfinished with no MH on its open tasks
        # accumulators
        self.mh = defaultdict(float)  # hours spent on this site's work by label (own + helpers)
        self.mh_own = 0.0
        self.mh_helpers = 0.0
        self.mh_given = defaultdict(float)
        self.edges = defaultdict(float)  # (helper idx, stage, kind) -> MH  (owner side)
        self.n_help_recv = 0
        self.n_help_given = 0
        self.n_requests = 0
        self.n_relay_towers = 0  # towers whose relay was chosen (ADD-4 S1: relay_share_chosen)
        self.relay_made = set()  # towers whose relay hand-off was executed (a helper hauled leg 1; S1: relay_share_made)
        self.n_imitations = 0
        self.n_explore = 0
        self.faces_used_n = 0

    # ------------------------------------------------------------------ ghost state
    def save(self):
        # C38: the snapshot cached by Model.snapshot() at this season start (same state, same values)
        snap = getattr(self, "_snap", None)
        return (self.uid, snap if snap is not None else self.snapshot())

    def snapshot(self):
        thr = self.p["cooperation"]["alliance_threshold"]
        trusted = tuple(sorted(k for k, v in self.trust.items() if v >= thr))
        return (self.status, self.builders, self.skill["quarry"], self.skill["dress"], self.skill["build"],
                self.backlog_days(), self.last_cost_t, self.last_strat, trusted, self.defector)

    def reset_season(self):
        """Season start: no asks (O3). Accepted help parts persist (addendum j)."""
        self.req_states = []

    # ------------------------------------------------------------------ helpers
    def factor_owner(self, stage):
        return mech.owner_factor(self.p, self.d, self.tower, self.skill.get(stage, 0.0))

    def _blocks(self):
        if self._blk is None:
            rng, self._site_rng = self._site_rng, None
            if rng is None:  # blocks freed earlier: replay the site stream
                rng = mech.site_stream(self.p, self.seed, self.uidn)
                mech.first_site_draw(rng, self.p, self.towers)  # first draw of the site stream (residents / U)
            m, tw = mech.draw_blocks(rng, self.p, self.towers, self.mf_site, self.vf_blocks)
            self._blk = (m, tw.astype(np.int16))  # C37: tower index < TWR_N fits int16 (same comparisons)
        return self._blk

    @property
    def block_masses(self):
        return self._blocks()[0]

    @property
    def block_tower(self):
        return self._blocks()[1]

    def tower_masses(self, t, face=None):
        """Block masses of tower t: drawn with the SITE's mass factor (O1: one stone per site, PARAMETERS.md 60), so
        every face hauls the same masses. A view of the block array (run-time fix: no copy)."""
        base = self._tm.get(t)
        if base is None:
            masses, tower = self._blocks()
            # OP085 run-time fix: blocks are assigned to towers in draw order (tower index non-decreasing), so a
            # tower's blocks are a slice (a view, no copy) of the trimmed block array
            a, b = np.searchsorted(tower, [t, t + 1], side="left")
            base = self._tm[t] = masses[int(a):int(b)]
        return base

    _pc = None  # pieces cache, only while the face priors are computed (activate)

    def pieces_of(self, t, face, masses):
        """mech.tower_pieces; while activate() prices every face, faces with the same split rule (O1: one pull per
        site for its land faces) share the split (same values)."""
        if self._pc is None:
            return mech.tower_pieces(self.p, self.d, face, masses, self.builders)
        key = (t, face["mode"], face.get("mu"))
        r = self._pc.get(key)
        if r is None:
            r = self._pc[key] = mech.tower_pieces(self.p, self.d, face, masses, self.builders)
        return r

    def face_setup(self, face, for_estimate):
        """Setup of a fresh face region (C23; O15: a sea face on a region the site already opened is not fresh);
        shared quarries (4.3): none on a region opened by the community or a current ally."""
        c = self.p["cooperation"]
        W = self.world
        key = mech.face_key(face)
        fresh = key not in self.used_faces
        setup = c["setup_mh"] if fresh else 0.0
        allies = None
        if setup and c["shared_quarry"] and W is not None:
            op = W.opened.get(key)
            if op:
                allies = self.allies()
                if op & allies:
                    setup = 0.0  # 4.3: the face region was opened by an ally
        if not for_estimate:
            if fresh:
                self.used_faces.add(key)
            if c["shared_quarry"] and W is not None:
                W.opened.setdefault(key, set()).add(self.idx)
        return setup, allies

    def build_tasks(self, t, fi, ri, for_estimate=False, trk=0):
        if self.tb:
            return self.build_tasks_tb(t, fi, ri, trk, for_estimate)
        if self.w3 is not None:
            return mw3.build_tasks(self, t, fi, ri, for_estimate)
        p, d = self.p, self.d
        face = self.faces[fi]
        masses = self.tower_masses(t, face)
        pieces, cuts = self.pieces_of(t, face, masses)
        n = len(pieces)
        jh = p["cooperation"]["join_hands_per_block"]
        setup, _al = self.face_setup(face, for_estimate)
        if not for_estimate:
            # reporting only (sea-transport use, D034): which face each committed tower used
            self.face_log.append((int(t), str(face["mode"]), int(face["face_id"]), int(face.get("rank", -1)), int(ri)))
        fq = 1.0 if for_estimate else self.factor_owner("quarry")
        fd = 1.0 if for_estimate else self.factor_owner("dress")
        fb = 1.0 if for_estimate else self.factor_owner("build")
        leg1, leg2, hoist = mech.transport_mh(p, d, face, pieces, ri)
        hoist += mech.rail_lay_mh(p, face, self.towers)  # ADD-4 L1: the tower's share of the rail laying (owner)
        rule = mech.lift_rule(p, self.site_type)
        tasks = [  # O13: SCENARIOS.md 3 "task chain quarry -> dress -> [track] -> transport or relay -> build"
            Task("quarry", [Chunk("setup", setup), Chunk("split", cuts * p["stages"]["split_cost_mh"]),
                            Chunk("quarry", mech.quarry_base_ph(p, d, face["on_outcrop"], face["cls"]),
                                  disc=True, join=True, cap=jh["quarry"] * n)], fq),
            Task("dress", [Chunk("dress", mech.dress_base_ph(p, d, self.towers, face["cls"]),
                                 disc=True, join=True, cap=jh["dress"] * n)], fd),
            Task("transport", ([Chunk("transport", leg1, join=True, relay=True, amt2=leg2)] if ri > 0
                               else [Chunk("transport", leg2)]) + [Chunk("transport", hoist)], 1.0),
            Task("build", course_chunks(p, d, mech.build_base_ph(d), lift_by_course(p, d, rule, n), n,
                                        merged=for_estimate), fb),
        ]
        tasks = [tk for tk in tasks if tk.chunks]
        return tasks, float(np.sum(masses)) / 1000.0

    def est_own_h(self, tasks):
        h = 0.0
        for tk in tasks:
            for c in tk.chunks:
                h += (c.amt * tk.factor if c.disc else c.amt) + c.amt2
        return h

    def backlog_days(self):
        """O5 (SCENARIOS.md 4.1): sum over the open tasks of (total - done) / (B x hours_per_day); a community whose
        first tower is not planned yet has no open task. Addendum j: the open help parts it holds are open tasks.
        OP283: so are its open repair tasks (13, OP282: build-stage tasks of its pool), whatever its status."""
        own = self.est_own_h(self.tasks) if self.status == ACTIVE else 0.0
        reps = self.w3.repairs if self.w3 is not None else None
        if self.held:
            own += sum(pt.remaining_h() for pt in self.held)
        elif self.status != ACTIVE and not reps:
            return 0.0
        if reps:
            own += sum(r.amt for r in reps)
        return own / (self.builders * self.p["time"]["hours_per_day"])

    # ------------------------------------------------------------------ activation and strategy (4.1)
    TB_REQ = ("req_quarry", "req_dress", "req_build")

    def activate(self, season):
        """4.1 priors: face = -(whole-route MH + sum of stage MH + setup) / tonnes of tower 0 (O9); the other
        dimensions start at 0 (O22: the spec gives a prior for the face only)."""
        self.status = ACTIVE
        self.start_season = season
        c = self.p["cooperation"]
        q = []
        self._pc = {}
        for i in range(len(self.faces)):
            tasks, tonnes = self.build_tasks(0, i, 0, True)
            q.append(-self.est_own_h(tasks) / tonnes)
        self._pc = None
        q = np.array(q)
        self.dims = ["face", *self.TB_REQ, "relay"] + (["track"] if c["tracks"] else [])
        self.qd = {"face": q}
        for k in self.dims[1:]:
            self.qd[k] = np.zeros(self.n_relay if k == "relay" else 2)
        self.q_face = q  # reporting compatibility

    activate_tb = activate

    def face_fixed(self):
        """Face index fixed without draws: fixed_quarry_face (4.4) or the near-site rule (ADD-1: face 0)."""
        if self.fixed_face is not None:
            return min(self.fixed_face, len(self.faces) - 1)
        if self.near:
            return 0
        return None

    def start_tower(self, snap):
        """4.1 (headline and tower base): per tower u_imit, then per dimension (face unless fixed or a near site,
        req_quarry, req_dress, req_build, relay, track when tracks are on) two draws u_eps, u_pick (C44); imitation
        copies the cheapest-per-tonne neighbour's strategy (face by outcrop region, O6) unless the face is fixed."""
        p = self.p
        c = p["cooperation"]
        rng = self.rng
        eps = c["epsilon"]
        u_imit = rng.random()
        ch = {}
        ff = self.face_fixed()
        for k in self.dims:
            if k == "face" and ff is not None:
                ch[k] = ff  # no draws for this dimension (4.4 / ADD-1: skipped, not drawn and discarded)
                continue
            ue, up = rng.random(), rng.random()
            ch[k] = mech.eps_greedy_tb(self.qd[k], ue, up, eps)
            self.n_explore += int(ue < eps)
        if c["imitation"] and u_imit < c["p_imit"]:
            best = None
            for (j, _dk, _th) in self.neighbours:
                s = snap.get(j)
                if s is None or s[6] < 0:
                    continue
                if self.last_cost_t >= 0 and s[6] >= self.last_cost_t:
                    continue
                if best is None or (s[6], j) < best[0]:
                    best = ((s[6], j), s[7])
            if best is not None:
                mode, fkey, req, rrel, trk = best[1]
                if ff is None:
                    match = [i for i, f in enumerate(self.faces) if mech.face_key(f) == fkey]
                    same = [i for i in match if self.faces[i]["mode"] == mode]
                    if same or match:
                        ch["face"] = (same or match)[0]
                for k, v in zip(self.TB_REQ, req):
                    ch[k] = v
                ch["relay"] = rrel
                if "track" in ch:
                    ch["track"] = trk
                self.n_imitations += 1
        fi = ch["face"]
        face = self.faces[fi]
        if not mech.relay_eligible(p, face):
            ch["relay"] = 0
        if "track" in ch and face["mode"] != "land":
            ch["track"] = 0
        ri = ch["relay"]
        self.choice = ch
        self.req = tuple(int(ch[k]) for k in self.TB_REQ)
        self.strategy = (fi, ri)
        self.n_relay_towers += int(ri > 0)
        if self.addition_party is not None and self.tower >= 1:  # O30: the additions are built by the addition crew
            self.builders = self.addition_party
            self.addition_party = None
        self.tasks, self.tower_tonnes = self.build_tasks(self.tower, fi, ri, False, ch.get("track", 0))
        for tk in self.tasks:
            tk.tower_idx = self.tower
            if self.world is not None:
                tk.seq = self.world.next_seq()  # addendum j: creation order
        self.tonnes += self.tower_tonnes
        self.tower_est = self.est_own_h(self.tasks)
        self.tower_own_h = 0.0
        self.tower_all_h = 0.0

    start_tower_tb = start_tower

    def finish_tower(self, season, snap, defer_start=False):
        """4.1: reward -(own MH of the tower) / tonnes, alpha update of the chosen action of every dimension (relay only
        on a relay-eligible face, track only on a land face, face not when fixed / near). The imitation cost is the
        same own MH per tonne (O18)."""
        p = self.p
        fi, ri = self.strategy
        face = self.faces[fi]
        r = -self.tower_own_h / self.tower_tonnes
        ff = self.face_fixed()
        for k in self.dims:
            if k == "face" and ff is not None:
                continue
            if k == "relay" and not mech.relay_eligible(p, face):
                continue
            if k == "track" and face["mode"] != "land":
                continue
            a = self.choice[k]
            self.qd[k][a] = mech.q_update(p, self.qd[k][a], r)
        self.last_strat = (face["mode"], mech.face_key(face), self.req, ri, self.choice.get("track", 0))
        self.last_cost_t = self.tower_own_h / self.tower_tonnes
        self.tower += 1
        if self.tower >= self.n_build:
            self.status = DONE
            self.finish_season = season
            self.finish_t = self._t_in_season
            self.tasks = []
            self._blk = None  # C37: blocks are not needed after the last tower
            self._tm = {}
        elif not defer_start:
            self.start_tower(snap)

    def resume(self, season, limit, builders=None):
        """10.1: a staged site's additions start (its cohort started); the party may change (addition_crew_factor).
        builders0 keeps the drawn party (R4)."""
        self.tower_limit = limit
        if builders is not None:
            self.builders = int(builders)
            self.addition_party = None
        self.status = ACTIVE
        self._resume = True

    # ------------------------------------------------------------------ tower-formula base (wave 2, D044)
    def allies(self):
        """Communities allied with this one now: mutual trust >= alliance_threshold (own trust live, the other's
        from the season-start snapshot). Empty without trust (4.1: nobody is allied)."""
        c = self.p["cooperation"]
        if not c["trust"] or self.world is None or not self.trust:
            return set()
        thr, snap, me = c["alliance_threshold"], self.world.snap, self.idx
        return {j for j, v in self.trust.items() if v >= thr and j in snap and me in snap[j][8]}

    def build_tasks_tb(self, t, fi, ri, trk, for_estimate):
        """SCENARIOS.md 3.1/3.3: Webster stages for every tower, chain quarry -> dress -> [track] -> transport or
        relay -> build; setup on a fresh face as an extra skill never discounts (shared quarries: 4.3)."""
        p, d = self.p, self.d
        c = p["cooperation"]
        W = self.world
        face = self.faces[fi]
        masses = self.tower_masses(t, face)
        setup, allies = self.face_setup(face, for_estimate)
        if not for_estimate:
            self.face_log.append((int(t), str(face["mode"]), int(face["face_id"]), int(face.get("rank", -1)), int(ri)))
        fq = 1.0 if for_estimate else self.factor_owner("quarry")
        fd = 1.0 if for_estimate else self.factor_owner("dress")
        fb = 1.0 if for_estimate else self.factor_owner("build")
        tracks = W.tracks if W is not None else None
        usable = None
        track_mh = 0.0
        if tracks is not None:
            usable = (allies if allies is not None else self.allies()) | {self.idx}
            if trk and not for_estimate and face["mode"] == "land" and face.get("route") is not None:
                a, n = face["route"]
                length = tracks.claim(a, a + n, self.idx)
                if length > 0:
                    track_mh = self.share_track_cost(c["track_cost_mh_per_m"] * length, face, usable)
        leg1, leg2, hoist, pieces, cuts = mtb.transport_mh(p, d, face, masses, self.builders, ri, tracks, usable)
        n = len(pieces)
        jh = c["join_hands_per_block"]
        ls, w = p["stages"]["lift_share_of_build"], d["course_mass_shares"]
        tr_task = Task("transport", ([Chunk("transport", leg1, join=True, relay=True, amt2=leg2)] if ri > 0
                                     else [Chunk("transport", leg2)]) + [Chunk("transport", hoist)], 1.0)
        if ri > 0 and tracks is not None:
            tr_task.reprice = (face, masses, ri, leg1)
        tasks = [
            Task("quarry", [Chunk("setup", setup), Chunk("split", cuts * p["stages"]["split_cost_mh"]),
                            Chunk("quarry", d["tb_quarry_ph"], disc=True, join=True, cap=jh["quarry"] * n)], fq),
            Task("dress", [Chunk("dress", d["tb_dress_ph"], disc=True, join=True, cap=jh["dress"] * n)], fd),
            Task("track", [Chunk("track", track_mh)], 1.0),
            tr_task,
            # O4: one build stage (walling + lift, 3.1) laid course by course, hands capped per block of the course.
            # Addendum k2 (OP287): Webster's lift share of the stage (lift_share_of_build) is lift, never discounted
            # (addendum k); spread over the courses by the course mass shares like the walling (no stair/lever rule)
            Task("build", course_chunks(p, d, d["tb_build_ph"] * (1.0 - ls), d["tb_build_ph"] * ls * w, n,
                                        merged=for_estimate), fb),
        ]
        tasks = [tk for tk in tasks if tk.chunks]
        return tasks, float(np.sum(masses)) / 1000.0

    def share_track_cost(self, cost, face, usable):
        """4.3: the cost is split equally among the owner and its non-defector allies within R_m; each payer gets
        a track task; non-owners also walk to the quarry (B x distance / return_walk_ms, as the handover walk).
        Returns the owner's share."""
        W = self.world
        payers = []
        if len(usable) > 1:
            snap = W.snap
            nb = {j for (j, _dk, _th) in self.neighbours}
            payers = sorted(j for j in usable if j != self.idx and j in nb and not snap[j][9])
        share = cost / (1 + len(payers))
        walk = self.p["transport"]["return_walk_ms"]
        for j in payers:
            dm = math.hypot(W.x[j] - face["qx"], W.y[j] - face["qy"])
            W.agents[j].add_track_job(share, W.agents[j].builders * dm / walk / 3600.0)
        return share

    def add_track_job(self, share, walk_mh):
        """An ally's share of a track (4.3): a track task after its dress task (or after its head task), or, for a
        community with no open tasks, booked at once (no capacity used)."""
        amt = share + walk_mh
        if self.status == ACTIVE and self.tasks:
            pos = next((k + 1 for k, tk in enumerate(self.tasks) if tk.stage == "dress"), 1)
            tk = Task("track", [Chunk("track", amt)], 1.0)
            tk.tower_idx = self.tower
            if self.world is not None:
                tk.seq = self.world.next_seq()
            self.tasks.insert(max(1, min(pos, len(self.tasks))), tk)
            self.tower_est += amt
        else:
            self.mh["track"] += amt
            self.mh_own += amt

    def place_travel_h(self, j, stage, th_site):
        """Handover walk (4.2): one way from the helper to the place: the quarry point for quarry, dress and relay
        leg 1, the site for build (where the people sea table applies when shorter, C46)."""
        if stage == "build":
            return th_site
        W = self.world
        face = self.faces[self.strategy[0]]
        dm = math.hypot(W.x[j] - face["qx"], W.y[j] - face["qy"])
        return dm / self.p["transport"]["return_walk_ms"] / 3600.0

    def handover_days(self, task, hands, fh):
        """Days a helper needs to perform the whole stage task alone (4.2): MH = base x skill(helper) + extras;
        on a relay only leg 1."""
        rate = self.p["time"]["hours_per_day"] * hands
        tot = 0.0
        for ch in task.chunks:
            if task.stage == "transport" and not ch.relay:
                continue
            tot += ch.amt * (fh if ch.disc else 1.0)
        return tot / rate

    # ------------------------------------------------------------------ cooperation (owner side)
    def head_stage(self):
        if self.status != ACTIVE or not self.tasks:
            return None
        tk = self.tasks[0]
        if tk.blocked or not any(c.join for c in tk.chunks):
            return None
        return tk.stage

    def season_plan(self):
        """[(task index, start day)] of the open tasks the owner reaches in this season working alone from day 0
        (own builders, own factors; analytic). Stops at a blocked gate (included: the lintel is reached)."""
        hpd = self.p["time"]["hours_per_day"]
        sd = float(self.p["time"]["season_days"])
        rate = hpd * self.builders
        t, out = 0.0, []
        for k, tk in enumerate(self.tasks):
            if t >= sd - EPS:
                break
            out.append((k, t))
            if tk.blocked:
                break
            for ch in tk.chunks:
                t += ((ch.amt + ch.amt2) if ch.relay else ch.amt * (tk.factor if ch.disc else 1.0)) / rate
        return out

    def dry_run_days(self, hands, factor, task=None, horizon=None):
        """Days a helper with these hands/factor would work on `task` (default the head task) within `horizon` days
        (default the season), the owner working alongside (C26)."""
        task = self.tasks[0] if task is None else task
        sd = self.p["time"]["season_days"]
        horizon = sd if horizon is None else horizon
        return help_days(task, self.builders, self.p["time"]["hours_per_day"], hands, factor, horizon, sd)

    def plan_requests(self, snap):
        """O3 (PARAMETERS.md 147, 160): every joinable task the owner reaches this season (season_plan) is asked for
        help before the owner does it: up to max_asks candidates in turn, the first that accepts helps. A stage is
        asked only if its req dimension is 1 (4.1); transport only for relay leg 1 (C28)."""
        self.req_states = []
        c = self.p["cooperation"]
        if not c["requests"] or self.status != ACTIVE or not self.tasks:
            return
        self._cbase = None  # started neighbours of this season, built once (first ask)
        for k, t0 in self.season_plan():
            tk = self.tasks[k]
            if tk.req_part is not None:
                continue  # addendum j: an accepted help part stays with its helper; the task is not asked again
            if tk.blocked or not any(ch.join for ch in tk.chunks):
                continue
            if tk.stage in STAGE_REQ and not self.req[STAGE_REQ[tk.stage]]:
                continue
            if not self.handover and not any(ch.relay for ch in tk.chunks):
                room = max((ch.cap for ch in tk.chunks if ch.join), default=0.0) - self.builders
                if self.food_hands_cap is not None:
                    room = min(room, self.food_hands_cap - self.builders)
                if room <= 0:
                    continue  # the hands cap leaves no room for a helper: no candidate could join (no ask)
            if not self.handover:  # owner-alone time before the first joinable chunk: a helper must reach it
                rate = self.p["time"]["hours_per_day"] * self.builders
                tj = t0
                for ch in tk.chunks:
                    if ch.join:
                        break
                    tj += ch.amt * (tk.factor if ch.disc else 1.0) / rate
                if tj >= float(self.p["time"]["season_days"]) - EPS:
                    continue  # no candidate could work on it this season (no ask)
            self.req_states.append(ReqState(tk, tk.stage, t0, self._candidates(snap, tk.stage)))

    _cbase = None

    def _candidates(self, snap, stage):
        """Candidates of one task in asking order, as (j, dk, th, kind, broker):
        - networks (7): tie candidates by (hops, distance, index), then (P_D7, trust on) the non-tied R_m candidates;
        - else R_m candidates (started communities) by (skill MULTIPLIER of the stage if specialisation, lower =
          more experienced (O16); -T(i->j); distance; index) (4.1; no allies-first key, O10)."""
        c = self.p["cooperation"]
        si = STAGE_SKILL_IDX.get(stage)
        W = self.world
        net = W.net if W is not None else None
        tied = ()
        if net is not None:
            ties, tied = self._tie_candidates(snap, stage)
            yield from ties
            if not c["trust"]:
                return
        if self._cbase is None:
            trust0, tget = c["trust0"], self.trust.get
            base = []
            for (j, dk, th) in self.neighbours:
                s = snap.get(j)
                if s is None or s[0] == WAITING:
                    continue
                base.append((-tget(j, trust0), dk, j, th, s))
            self._cbase = base
        base = self._cbase
        idx = [k for k, b in enumerate(base) if b[2] not in tied] if tied else range(len(base))
        if si is not None and c["specialisation"]:
            ex = self.d["skill_exponent"]
            order = sorted(idx, key=lambda k: ((1.0 + base[k][4][si]) ** ex, base[k][0], base[k][1], base[k][2]))
        else:
            order = sorted(idx, key=lambda k: base[k][:3])
        for k in order:  # an index list (not key tuples) per task: light when every site is active at once (P100)
            b = base[k]
            yield (b[2], b[1], b[3], 0, 0.0)

    def _tie_candidates(self, snap, stage):
        """Section 7: started communities within `reach` hops along the stage's ties (breadth-first, neighbours in
        index order), ordered by (hops, distance, index); not reordered by skill. Each onward hop costs the owner
        broker_people walking there and back (accounting only, charged per ask)."""
        W = self.world
        p = self.p
        hop = mnet.bfs(W.net[mnet.STAGE_SET[stage]], self.idx, p["networks"]["reach"], W.removed)
        cand = []
        for j, (h, _par) in hop.items():
            s = snap.get(j)
            if s is None or s[0] == WAITING:
                continue
            cand.append((h, math.hypot(W.x[j] - self.x, W.y[j] - self.y) / 1000.0, j))
        cand.sort()
        out = []
        for h, dk, j in cand:
            broker = 0.0
            if h >= 2:
                path = [j]
                while path[-1] != self.idx:
                    path.append(hop[path[-1]][1] if path[-1] in hop else self.idx)
                broker = mnet.broker_mh(p, path[::-1], W.x, W.y)
            out.append((j, dk, W.travel_h(self.idx, j, dk), 1, broker))
        return out, set(hop)

    def next_ask(self, si, snap):
        """The next valid candidate of request si (hands > 0 and some work this season), or None when the task has
        had max_asks asks or no candidate is left. Returns (j, dk, kind, broker, dreq, walk_days)."""
        st = self.req_states[si]
        c = self.p["cooperation"]
        if st.done or st.asked >= c["max_asks"]:
            st.done = True
            return None
        hpd = self.p["time"]["hours_per_day"]
        sd = float(self.p["time"]["season_days"])
        tk = st.task
        si_sk = STAGE_SKILL_IDX.get(st.stage)
        cap = max((ch.cap for ch in tk.chunks if ch.join and not ch.relay), default=math.inf)
        relay = any(ch.relay for ch in tk.chunks)
        for (j, dk, th, kind, broker) in st.cands:
            s = snap[j]
            hands = s[1] if (self.handover or relay) else min(s[1], max(0, cap - self.builders))
            if self.food_hands_cap is not None:  # section 11 (food cap): hands a helper can add <= food cap - B_owner
                hands = min(hands, max(0, self.food_hands_cap - self.builders))
            if hands <= 0:
                continue
            fh = mech.skill_factor(self.p, self.d, s[si_sk]) if si_sk is not None else 1.0
            if self.handover:
                dreq = self.handover_days(tk, hands, fh)
                th = self.place_travel_h(j, st.stage, th)
                walk_days = th / hpd
            else:  # addendum j: the part's work (f x MH of the joinable chunks), no season horizon
                dreq = mht.join_mh(tk, self.builders, hands, fh)
                walk_days = 2.0 * th / hpd
            if dreq <= EPS:
                continue
            st.asked += 1
            st.cur = (j, hands, fh, th, dreq, kind)
            if st.asked == 1:
                self.n_requests += 1
            return (j, dk, kind, broker, dreq, walk_days)
        st.done = True
        return None

    def accept_reply(self, si, j, acc, busy, kind):
        """Owner side of a reply to request si (trust and tie-loss bookkeeping is in Model.step). Addendum j: the
        accepted help is a part of the stage, a task of helper j (helptime.make_join_part / make_handover_part)."""
        st = self.req_states[si]
        if not acc:
            return None
        st.done = True
        _j, hands, fh, th, _dreq, _kind = st.cur
        helper = self.world.agents[j]
        seq = self.world.next_seq()
        if self.handover:  # 4.2: B_helper x one-way walk to the place
            part = mht.make_handover_part(self, helper, st.task, hands, fh, hands * th, kind, seq)
        else:  # C14: hands x one round trip
            part = mht.make_join_part(self, helper, st.task, hands, fh, hands * 2.0 * th, kind, seq)
        st.task.req_part = part
        return part

    # ------------------------------------------------------------------ cooperation (helper side)
    def free_days(self):
        """Addendum j: accepting reserves no days; the whole season is the helper's pool."""
        return float(self.p["time"]["season_days"])

    def consider(self, owner_idx, dist_km, snap_self, kind=0, walk_days=0.0):
        """Decide one help request (requests arrive sorted by owner index). Returns (accepted, busy).
        busy = cannot help: not started (O2 kept) (addendum j: no days are reserved, so a started community is never
        out of days; every started candidate draws, O21 part 2).
        kind 1 = along a network tie: rng_j.random() < p_tie, no trust (section 7).
        Audit J1 (OP272; addendum j, SCENARIOS 4.1): in help runs the backlog term is the helper's LIVE
        backlog_days() (own open tasks and every open help part it holds, parts accepted earlier this season
        included), not the season-start snapshot."""
        if self.status == WAITING or self.free_days() - walk_days <= EPS:
            return False, True
        if self.defector:
            return False, False
        if self.w3 is not None and self.w3.feast is not None and kind == 0:
            return mw3.consider_feast(self, owner_idx, dist_km, snap_self, self.accept_backlog(snap_self)), False
        if kind == 1:
            return bool(self.rng.random() < self.p["networks"]["p_tie"]), False
        tr = self.trust.get(owner_idx, self.p["cooperation"]["trust0"]) if self.p["cooperation"]["trust"] \
            else self.p["cooperation"]["trust0"]
        pr = mech.accept_prob(self.p, tr, self.accept_backlog(snap_self), dist_km)
        return bool(self.rng.random() < pr), False

    def accept_backlog(self, snap_self):
        """backlog_days of the acceptance logit: live in help runs (audit J1, OP272), else the snapshot value."""
        return self.backlog_days() if getattr(self.world, "joint", False) else snap_self[5]

    # ------------------------------------------------------------------ execution
    def own_days(self):
        """Addendum j: no days are reserved for help; the season is the community's (help runs: helptime)."""
        return float(self.p["time"]["season_days"])

    def task_done_credit(self, task):
        """ADD-7b (spec addendum 7b): one +1 skill credit per completed stage task (tower or extra unit), to ONE
        community. Addendum j: a helper's share is its help part (helptime.HelpPart; one request part per task, never
        re-asked). Join: f = h_eff / (B_owner + h_eff), per discounted chunk split off, weighted by the base split
        (f = helper base / (helper base + owner base left on the same chunks)); the helper gets the credit if
        f > 0.5, else the owner. Handover (PI ruling): the helper performed the handed-over stage and gets the
        credit, no share test. Levy and lintel parts earn no credit (15.1, 14.10). Without specialisation a credit
        chosen for a helper is booked to nobody. Lift (not discounted) gives no share; the mason vault no credit.
        The owner's credit is booked now; a helper's at the end of the season (a credit-only report)."""
        if not (task.stage in self.skill and task.base_disc > 0 and task.skill_credit):
            return
        cand = [pt for pt in task.parts if pt.kind in (mht.REQ, mht.TIE) and (pt.hb > 0 or pt.handover)]
        if len(cand) > 1:
            self.n_multi_helper[task.stage] += 1  # diagnostic only (diag_add7b.json)
        win = None
        if task.helper_credit and cand:
            if self.handover:  # PI ruling: the helper performed the stage, no base-work share test
                win = min(cand, key=lambda pt: (-pt.hb, pt.idx)).idx
            else:
                f = {pt.idx: (pt.hb / (pt.hb + pt.ob) if pt.hb > 0 else 0.0) for pt in cand}
                j = min(f, key=lambda k: (-f[k], k))
                if f[j] > 0.5:
                    win = j
        if win is None:
            self.skill[task.stage] += 1.0
        elif self.p["cooperation"]["specialisation"]:
            self.credit_out.append((win, task.stage))

    def slot_reports(self):
        """Credit-only reports (ADD-7b) of a season run without help parts (no help switch on). Help runs report
        through helptime.SeasonSim (one report per help part that worked in the season, plus these)."""
        reports = [(h, self.idx, stage, 0.0, 0.0, 1.0) for (h, stage) in self.credit_out]
        self.credit_out = []
        return reports

    def tower_charged(self, h, task=None):
        """Charged MH of the tower a task belongs to (wave 3, 13: the repair base, O27)."""
        if self.w3 is not None:
            mw3.charge(self, h, task)

    def execute_season(self, season, snap):
        """Run own work for the season (runs with no help switch; help runs: helptime.SeasonSim); returns the
        credit-only reports [(helper idx, owner idx, stage, work, walk, credit)]."""
        if self.w3 is not None:
            return mw3.execute_season(self, season, snap)
        if self.status != ACTIVE:
            return []
        hpd = self.p["time"]["hours_per_day"]

        def on_hours(label, own_h, hel_h):
            self.mh[label] += own_h + hel_h
            self.mh_own += own_h
            self.mh_helpers += hel_h
            self.tower_own_h += own_h
            self.tower_all_h += own_h + hel_h

        clock = [0.0]

        def on_task_done(task):
            self.task_done_credit(task)  # ADD-7b: one credit per stage task, to the owner or one helper
            if not self.tasks:
                # own work is placed first in the season (C33): days used before this run_tasks call + its clock
                self._t_in_season = (days0 - days) + clock[0]
                self.finish_tower(season, snap)

        days = days0 = self.own_days()
        while days > EPS and self.status == ACTIVE:
            used = run_tasks(self.tasks, self.builders, hpd, days, None, on_task_done, on_hours, clock)
            days -= used
            if used <= 0.0 and self.status == ACTIVE and self.tasks:
                raise RuntimeError(f"no progress for {self.UID}")
        return self.slot_reports()

    def apply_report(self, owner_idx, stage, work, walk, credit):
        # 4.1 / ADD-7b: helpers earn a stage credit only with specialisation (credit-only reports are not even sent
        # without it)
        if credit > 0 and stage in self.skill and self.p["cooperation"]["specialisation"]:
            self.skill[stage] += credit
        if work <= 0 and walk <= 0:
            return  # ADD-7b: a credit-only report: no job, no walk, no help count
        self.mh_given[stage] += work
        self.mh_given["helper_walk"] += walk
        self.helped.add(owner_idx)
        self.n_help_given += 1


class GhostCommunity(core.Agent):
    """Read-only copy of a community on another rank (its season-start snapshot)."""

    def __init__(self, uid, state):
        super().__init__(id=uid[0], type=uid[1], rank=uid[2])
        self.state = state

    def save(self):
        return (self.uid, self.state)
