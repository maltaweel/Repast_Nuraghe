"""Simulation driver: repast4py SharedContext + SharedCSpace (spatial partition of communities over ranks),
ghost synchronisation for neighbour state, explicit MPI all-to-all messages for help requests,
responses and helper reports. Results are independent of the number of ranks (see docs/MODEL.md, 'Parallelism').
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from mpi4py import MPI
from repast4py import context as ctx
from repast4py import schedule, space
from repast4py.geometry import BoundingBox
from repast4py.space import ContinuousPoint

from . import helptime as mht
from . import mechanisms as mech
from . import wave3 as mw3
from .community import ACTIVE, DONE, LABELS, WAITING, Community, GhostCommunity


class World:
    """Wave 2 (D044): state shared between communities of one model (one process, D039): coordinates, the
    season-start snapshot, tracks (4.3), opened face regions (shared quarries, 4.3), network ties (7)."""

    def __init__(self, p, sites, extras):
        self.p = p
        self.x = sites["x"].to_numpy(dtype=float)
        self.y = sites["y"].to_numpy(dtype=float)
        self.uids = sites["UID"].tolist()
        self.agents = {}
        self.snap = {}
        self.tracks = extras.get("tracks")
        self.opened = {}
        self.net = extras.get("net")
        self.removed = set()  # P_D8: ties lost after tie_loss_refusals refusals
        self.refusals = defaultdict(int)
        self.joint = False  # set by Model: a help run (addendum j; audit J1 live backlog in the acceptance draw)
        self.ps = extras.get("people_sea") or {}
        self.levy = None  # wave 3 (15.1)
        self.masons = None  # wave 3 (15.2)
        self.seq = 0  # addendum j: creation order of tasks and help parts

    def next_seq(self):
        self.seq += 1
        return self.seq

    def travel_h(self, a, b, dk):
        """Straight-line walk between two sites, or the people sea table's time when shorter (section 6)."""
        th = dk * 1000.0 / self.p["transport"]["return_walk_ms"] / 3600.0
        if self.ps:
            t = self.ps.get((self.uids[a], self.uids[b]), self.ps.get((self.uids[b], self.uids[a])))
            if t is not None and t < th:
                th = t
        return th


class Model:
    def __init__(self, comm, p, d, sites, faces, neighbours, seed, extras=None):
        extras = extras or {}
        self.comm = comm
        self.rank = comm.Get_rank()
        self.nranks = comm.Get_size()
        self.p, self.d, self.seed = p, d, seed
        n = len(sites)
        self.n = n
        sites = sites.copy()
        # wave 3 (D049): switches of SCENARIOS.md sections 9-16 (one process: shared state, D039)
        self.w3 = mw3.active(p)
        w3s = extras.get("w3")
        if self.w3:
            if comm.Get_size() > 1:
                raise NotImplementedError("wave-3 switches need a one-process run (D039)")
            if mech.tower_base(p):
                raise NotImplementedError("wave-3 switches are defined on the headline engine only")
            if w3s is None:
                w3s = mw3.W3Static(p, sites)
        self.demog = mw3.sw(p, "demog")
        self.units = None
        self.staged = None
        # SCENARIOS.md section 5: phase_frac none = unphased start at time.start_rate (C32)
        self.unphased = p["time"]["phase_frac"] is None
        if self.unphased:
            if self.demog is not None:  # section 9: the demographic start rule replaces cohorts and start rate
                if p["time"].get("start_rate_used", False):
                    raise ValueError("switch.demog needs time.start_rate_used=false (section 9)")
            elif not p["time"].get("start_rate_used", False):
                raise NotImplementedError("phase_frac none with start_rate_used false = demographic start "
                                          "(SCENARIOS.md section 9), not implemented")
            if p["work_party"]["population_ceiling"] is not None:
                raise NotImplementedError("population ceiling under an unphased start is not defined (C32)")
            sites["cohort"] = -1
            self.n_phases = 0
            self.start_order = mech.run_stream(p, seed).permutation(n)
            self.start_acc = 0.0
            self.n_started = 0
        elif mw3.sw(p, "phase_order") is not None:  # section 10: cohorts of ordered units
            if self.demog is not None:
                raise ValueError("switch.demog is an unphased start rule")
            po = mw3.sw(p, "phase_order")
            if po["rule"] == "emulation":
                self.units = mw3.emulation_cohorts(seed, p, sites[["x", "y"]].to_numpy(float),
                                                   sites["TWR_N"].to_numpy())
            else:
                self.units, self.staged = mw3.order_units(seed, p, sites["TWR_N"].to_numpy(), sites["TYPE"].tolist())
            coh = np.full(n, -1, dtype=np.int64)
            for k, lst in enumerate(self.units):
                for i, _hi in lst:
                    if coh[i] < 0:
                        coh[i] = k
            sites["cohort"] = coh
            self.n_phases = len(self.units)
        else:
            if self.demog is not None:
                raise ValueError("switch.demog needs time.phase_frac=none (section 9)")
            sites["cohort"] = mech.cohorts(seed, p, n)
            self.n_phases = d["n_phases"]
        self.sites = sites
        self.cohort_members = [np.nonzero(sites["cohort"].to_numpy() == k)[0] for k in range(self.n_phases)]
        uid_to_idx = {u: i for i, u in enumerate(sites["UID"])}

        # --- population: residents for every site (site stream, first draw), ceiling per cohort ---
        towers = sites["TWR_N"].to_numpy()
        self.tower_formula = p["work_party"].get("builders_rule") == "tower_formula"
        if self.tower_formula != mech.tower_base(p):
            raise NotImplementedError("stages.tech_rules=none and work_party.builders_rule=tower_formula go together "
                                      "(SCENARIOS.md section 3)")
        if self.tower_formula and p["work_party"]["population_ceiling"] is not None:
            raise NotImplementedError("the tower-formula base has no residents rule: population_ceiling must be none")
        res = np.array([mech.first_site_draw(mech.site_stream(p, seed, int(u)), p, int(t))
                        for u, t in zip(sites["uid_int"], towers)])
        # ADD-4 S3: the ceiling is checked against the residents of ALL communities that exist (started or waiting:
        # every site of the run exists from season 0), once, in canonical site order; the redraw rule as written
        # (the old per-cohort check counted the active cohort only)
        self.ceiling_info = []
        cap = p["work_party"]["population_ceiling"]
        self.ceiling_binding = cap is not None and float(res.sum()) > float(cap)
        if n:
            new, kk, scaled = mech.apply_population_ceiling(p, seed, [int(t) for t in towers], list(res))
            res[:] = new
            self.ceiling_info.append(("all", kk, scaled))
        if self.tower_formula:  # 3.2: B from the tower formula (first site draw U); residents reported = B (C41)
            self.builders = np.array([mech.tower_formula_builders(p, int(t), u) for t, u in zip(towers, res)])
            res = self.builders.astype(float)
        else:
            self.builders = np.array([mech.builders_from_residents(p, r) for r in res])
        if w3s is not None and w3s.food_cap is not None:  # section 11 (food cap): B = max(1, min(B_drawn, cap)), before the split
            self.builders = np.maximum(1, np.minimum(self.builders, w3s.food_cap))
        self.residents = res
        # --- defectors: round(defector_frac N) sites from the run stream after the start permutation (4.1) ---
        self.defector = mech.draw_defectors(p, seed, n)
        # --- wave 2: shared state (tracks, shared quarries, networks need one process: D039 seed-parallel) ---
        c = p["cooperation"]
        self.labels = LABELS + (("track",) if c["tracks"] else ())
        if self.w3:  # wave 3: switch labels counted in mh_total (C70)
            S = mw3.switches(p)
            self.labels += tuple(lab for lab, k in (("found", "found"), ("fillcarry", "fill"), ("lintel", "lintel"))
                                 if S.get(k) is not None)
        if (c["tracks"] or c["shared_quarry"] or extras.get("net") is not None) and comm.Get_size() > 1:
            raise NotImplementedError("tracks, shared quarries and networks need a one-process run (D039)")
        if c["tracks"] and extras.get("tracks") is None:
            raise ValueError("cooperation.tracks=true needs the route moves (model.towerbase.Tracks)")
        if extras.get("tracks") is not None:
            extras["tracks"].owner[:] = -1  # tracks start empty in every seed
        self.world = World(p, sites, extras)
        # addendum j: with any help switch on (requests, levy, lintel helpers) every season is one fluid schedule of
        # the communities' pools (helptime.SeasonSim); help parts are tasks of other communities (one process)
        S0 = mw3.switches(p) if self.w3 else {}
        self.joint = bool(c["requests"] or S0.get("levy") is not None or S0.get("lintel") is not None)
        self.world.joint = self.joint  # audit J1 (OP272): help runs draw acceptance on the helper's live backlog
        if self.joint and comm.Get_size() > 1:
            raise NotImplementedError("addendum j: help parts are performed on the helper's capacity; help runs need "
                                      "a one-process run (D039)")
        if self.w3:
            if mw3.sw(p, "levy") is not None:
                self.world.levy = mw3.Levy(p, sites, self)
            if mw3.sw(p, "masons") is not None:
                self.world.masons = mw3.Masons(p, sites, self, w3s)
            self._maint_rng = np.random.default_rng([seed, 1401])  # 13: one island stream
            self.w3_static = w3s

        # --- repast4py context and space ---
        self.context = ctx.SharedContext(comm)
        x0, y0 = math.floor(sites["x"].min()) - 1, math.floor(sites["y"].min()) - 1
        xe = int(math.ceil(sites["x"].max() - x0)) + 2
        ye = int(math.ceil(sites["y"].max() - y0)) + 2
        self.offset = (x0, y0)
        box = BoundingBox(0, xe, 0, ye, 0, 0)
        buf = int(math.ceil(p["cooperation"]["R_m"]))
        self.space = space.SharedCSpace("sites", bounds=box, borders=space.BorderType.Sticky,
                                        occupancy=space.OccupancyType.Multiple, buffer_size=buf,
                                        comm=comm, tree_threshold=100)
        self.context.add_projection(self.space)
        lb = self.space.get_local_bounds()
        self.ghosts = {}
        local = []
        xs, ys = sites["x"].to_numpy(), sites["y"].to_numpy()  # C38: arrays / records, not row-wise pandas access
        for i in range(n):
            sx, sy = xs[i] - x0, ys[i] - y0
            if lb.xmin <= sx < lb.xmin + lb.xextent and lb.ymin <= sy < lb.ymin + lb.yextent:
                local.append(i)
        self.local_idx = local
        self.agents = {}
        recs = sites.to_dict("records")
        for i in local:
            row = recs[i]
            nb = neighbours[row["UID"]]
            if nb and isinstance(nb[0][0], str):  # UID-keyed lists (load_neighbours); run.py passes index lists
                nb = sorted((uid_to_idx[u], dk, th) for (u, dk, th) in nb)
            a = Community(i, self.rank, row, faces[row["UID"]], nb, p, d, seed)
            a.residents = float(res[i])
            a.builders = a.builders0 = int(self.builders[i])
            a.defector = bool(self.defector[i])
            a.world = self.world
            self.world.agents[i] = a
            self.agents[i] = a
            self.context.add(a)
            self.space.move(a, ContinuousPoint(xs[i] - x0, ys[i] - y0, 0))
        # global maps idx -> rank / repast uid
        allloc = comm.allgather(local)
        self.rank_of = np.empty(n, dtype=np.int64)
        for r, lst in enumerate(allloc):
            self.rank_of[lst] = r
        if sorted(i for lst in allloc for i in lst) != list(range(n)):
            raise RuntimeError("site partition is not a cover of all sites")
        self.uid_of = {i: (i, Community.TYPE, int(self.rank_of[i])) for i in range(n)}
        self.remote_nb = sorted({j for a in self.agents.values() for (j, _dk, _th) in a.neighbours
                                 if j not in self.agents})
        if self.w3:
            mw3.setup_sites(self, w3s)
        self.cohort = -1
        self.season = 0
        self.finished = False
        self.cohort_start = {}
        self.cohort_finish = {}
        # C38 (speed): season-start snapshots are cached per agent and recomputed only for agents whose
        # snapshot can have changed: ACTIVE now or at the previous snapshot, activated, or given a helper report.
        self._snap = None  # persistent {idx: snapshot tuple} handed to the agents (read-only)
        self._snap_dirty = set()
        self._prev_active = []
        self._active = set()  # local agents with status ACTIVE
        self._touched = set()  # agents whose commit/helper/request may be set (reset at season start)

    # ------------------------------------------------------------------ ghosts
    def restore(self, data):
        uid, state = data
        g = self.ghosts.get(uid)
        if g is None:
            g = GhostCommunity(uid, state)
            self.ghosts[uid] = g
        else:
            g.state = state
        return g

    def snapshot(self):
        if self._snap is None:
            ids = sorted(self.agents)
            self._snap = {}
        else:
            ids = sorted(self._snap_dirty.union(self._prev_active, self._active))
        for i in ids:
            a = self.agents[i]
            a._snap = a.snapshot()
            self._snap[i] = a._snap
        self._snap_dirty = set()
        self._prev_active = sorted(self._active)
        self.context.synchronize(self.restore)  # ghosts: Community.save sends the cached snapshot
        snap = self._snap
        for j in self.remote_nb:
            g = self.context.ghost_agent(self.uid_of[j])
            if g is None:
                raise RuntimeError(f"neighbour {j} not ghosted on rank {self.rank} (buffer too small?)")
            snap[j] = g.state
        return snap

    def alltoall(self, out):
        recv = self.comm.alltoall([out.get(r, []) for r in range(self.nranks)])
        return [m for lst in recv for m in lst]

    # ------------------------------------------------------------------ season
    def cohort_unfinished(self, k):
        loc = sum(1 for i in self.cohort_members[k] if i in self.agents and self.agents[i].status != DONE)
        return self.comm.allreduce(loc, op=MPI.SUM)

    def advance_cohorts(self):
        """Season-start rule: the next cohort starts at the first season start after the previous one is complete."""
        if self.units is not None:
            return self.advance_units()
        while True:
            if self.cohort >= 0 and self.cohort_unfinished(self.cohort) > 0:
                return True
            if self.cohort >= 0 and self.cohort not in self.cohort_finish:
                self.cohort_finish[self.cohort] = self.season - 1
            self.cohort += 1
            if self.cohort >= self.n_phases:
                return False
            self.cohort_start[self.cohort] = self.season
            for i in self.cohort_members[self.cohort]:
                if i in self.agents:
                    self.agents[i].activate(self.season)
                    self._active.add(i)

    def units_unfinished(self, k):
        """Section 10: units (site, tower limit) of cohort k whose towers are not all built."""
        return sum(1 for i, hi in self.units[k]
                   if self.agents[i].tower < (self.agents[i].n_build if hi is None else hi))

    def advance_units(self):
        """Section 10: a cohort of units starts only when no tower is under way anywhere (= the previous cohort's
        units are complete). A staged site's additions resume it (party max(1, floor(f B + 0.5)) with
        addition_crew_factor f)."""
        po = mw3.sw(self.p, "phase_order")
        f = po.get("addition_crew_factor")
        while True:
            if self.cohort >= 0 and self.units_unfinished(self.cohort) > 0:
                return True
            if self.cohort >= 0 and self.cohort not in self.cohort_finish:
                self.cohort_finish[self.cohort] = self.season - 1
            self.cohort += 1
            if self.cohort >= self.n_phases:
                return False
            self.cohort_start[self.cohort] = self.season
            for i, hi in self.units[self.cohort]:
                a = self.agents[i]
                lim = a.n_build if hi is None else hi
                if a.status == WAITING:
                    a.tower_limit = lim
                    if f is not None and hi is None and self.staged is not None and self.staged[i]:
                        # O30: a staged site whose keep and additions merged into one slice: the addition crew
                        # replaces B when the additions start (after the keep), as for a paused site
                        a.addition_party = max(1, int(math.floor(float(f) * a.builders + 0.5)))
                    a.activate(self.season)
                else:  # paused after its keep: the additions start
                    b = None if f is None else max(1, int(math.floor(float(f) * a.builders + 0.5)))
                    a.resume(self.season, lim, b)
                self._active.add(i)

    def advance_unphased(self):
        """SCENARIOS.md sections 3.4/5: each season acc += start_rate * N; sites start in the order
        permutation(N) of the run stream (seeds.run_stream) while the number started is below int(acc + 1e-9)."""
        if self.n_started < self.n:
            if self.demog is not None:  # section 9: target(t), t = season (0-based) = s - 1
                k = mw3.demog_target(self.n, float(self.demog["r"]), float(self.demog["span_seasons"]), self.season)
            else:
                self.start_acc += float(self.p["time"]["start_rate"]) * self.n
                k = min(self.n, int(self.start_acc + 1e-9))
            while self.n_started < k:
                i = int(self.start_order[self.n_started])
                if i in self.agents:
                    self.agents[i].activate(self.season)
                    self._active.add(i)
                self.n_started += 1
            return True
        return self.comm.allreduce(len(self._active), op=MPI.SUM) > 0

    def step(self):
        p = self.p
        more = self.advance_unphased() if self.unphased else self.advance_cohorts()
        if more and self.season >= p["time"]["max_seasons"]:
            under_way = self.comm.allreduce(sum(1 for a in self.agents.values() if a.status == ACTIVE), op=MPI.SUM)
            if under_way:  # addendum j: a run that reaches max_seasons with towers under way is an error
                raise RuntimeError(f"max_seasons {p['time']['max_seasons']} reached with {under_way} sites' towers "
                                   f"under way (season {self.season})")
        if not more or self.season >= p["time"]["max_seasons"]:
            self.finished = (not more) if self.unphased else self.cohort >= self.n_phases
            self._runner.stop()
            return
        if self.w3:
            if self.world.levy is not None:
                self.world.levy.new_season(self.season)
            if mw3.sw(p, "maintenance") is not None:
                mw3.maintenance_draws(self)
        snap = self.snapshot()
        self.world.snap = snap
        # C38: only ACTIVE agents act as owners; WAITING agents never hold commitments or asks and DONE
        # agents only as helpers (tracked in _touched). Same order (by index) as a loop over all agents.
        act = sorted(self._active)
        for i in self._touched:
            self.agents[i].reset_season()
        self._touched = set(act)
        # towers to start (activated this season)
        for i in act:
            a = self.agents[i]
            a.reset_season()
            if not a.tasks and (a.tower == 0 or a._resume):
                a._resume = False
                a.start_tower(snap)
        if self.w3 and mw3.sw(p, "lintel") is not None:  # 14.10: lintel asks before the normal requests
            mw3.lintel_asks(self, act, snap)
        # requests (O3): every joinable task an owner reaches this season is asked, up to max_asks candidates in
        # turn (round r = the r-th candidate of each task still without a helper); a helper may take several jobs.
        # Addendum j: an acceptance reserves nothing; it makes a help part, a task of the helper.
        c = p["cooperation"]
        for i in act:
            self.agents[i].plan_requests(snap)
        for rnd in range(c["max_asks"]):
            out = defaultdict(list)
            for i in act:
                a = self.agents[i]
                for si in range(len(a.req_states)):
                    r = a.next_ask(si, snap)
                    if r is None:
                        continue
                    j, dk, kind, broker, dreq, walk_days = r
                    out[int(self.rank_of[j])].append((j, i, si, dk, kind, dreq, walk_days, a.req_states[si].cur[1]))
                    if broker > 0:  # section 7: brokers walk each onward hop (charged to the owner, accounting)
                        a.mh["helper_walk"] += broker
                        a.mh_helpers += broker
                        a.tower_charged(broker)
            inc = sorted(self.alltoall(out))
            resp = defaultdict(list)
            for (j, i, si, dk, kind, dreq, walk_days, hands) in inc:
                h = self.agents[j]
                acc, busy = h.consider(i, dk, snap[j], kind, walk_days)
                if acc:
                    self._touched.add(j)
                    if self.joint:  # audit J1 (OP272): the part exists at once (one process), so every later draw
                        self.agents[i].accept_reply(si, j, acc, busy, kind)  # reads it in the live backlog
                resp[int(self.rank_of[i])].append((i, si, j, acc, busy, kind))
            back = sorted(self.alltoall(resp))
            for (i, si, j, acc, busy, kind) in back:
                a = self.agents[i]
                tr = a.trust.get(j, c["trust0"])
                if acc:
                    if not self.joint:
                        a.accept_reply(si, j, acc, busy, kind)
                    if c["trust"] and kind == 0:
                        a.trust[j] = mech.trust_after(p, tr, True, False)
                elif not busy and c["trust"] and kind == 0:
                    a.trust[j] = mech.trust_after(p, tr, False, j in a.helped)
                elif not busy and kind == 1 and p["networks"]["tie_loss_refusals"]:
                    w = self.world  # P_D8: after tie_loss_refusals refusals of i by j the i-j tie is removed
                    w.refusals[(i, j)] += 1
                    if w.refusals[(i, j)] >= int(p["networks"]["tie_loss_refusals"]):
                        w.removed.add((min(i, j), max(i, j)))
        for i in act:  # the asks are over: free their candidate lists (all sites at once in P100 rows)
            a = self.agents[i]
            a.req_states = []
            a._cbase = None
        # execution
        maint = self.w3 and mw3.sw(p, "maintenance") is not None
        rep_holders = [i for i, a in self.agents.items() if a.w3.repairs] if maint else []
        if maint and not self.joint:
            mw3.repair_only(self, self.season)  # help runs: repairs are pool tasks in helptime.SeasonSim (OP282)
        reps = defaultdict(list)
        if self.joint:  # addendum j: one schedule of every pool (own tasks and help parts)
            holders = [i for i, a in self.agents.items() if a.held]
            for r in mht.SeasonSim(self, self.season, snap, act).run():
                reps[int(self.rank_of[r[0]])].append(r)
            for i, a in self.agents.items():  # backlog_days of the helpers changes with their parts (C38 cache)
                if a.held:
                    self._snap_dirty.add(i)
                    self._touched.add(i)
            self._snap_dirty.update(holders)
        else:
            for i in act:
                for r in self.agents[i].execute_season(self.season, snap):
                    reps[int(self.rank_of[r[0]])].append(r)
        self._snap_dirty.update(rep_holders)  # OP283: backlog_days counts open repairs (C38 cache)
        for i in act:
            if self.agents[i].status != ACTIVE:  # DONE (or PAUSED, section 10.1)
                self._active.discard(i)
        for (h, o, stage, work, walk, credit) in sorted(self.alltoall(reps)):
            self.agents[h].apply_report(o, stage, work, walk, credit)
            self._snap_dirty.add(h)
        self.season += 1

    def run(self):
        # A runner owned by this model (same class as schedule.init_schedule_runner creates) instead of the
        # module-global one, so the model can be freed after its seed (C37).
        self._runner = schedule.SharedScheduleRunner(self.comm)
        self._runner.schedule_repeating_event(0, 1, self.step)
        self._runner.execute()
        self._runner = None

    # ------------------------------------------------------------------ results
    def gather_results(self):
        rows, edges, trust = [], [], []
        for i in sorted(self.agents):
            a = self.agents[i]
            yrs = (a.finish_season - a.start_season + 1) if a.finish_season >= 0 else -1
            r = {"UID": a.UID, "idx": i, "TYPE": a.site_type, "TWR_N": a.towers, "TWR_FILL": a.twr_fill,
                 "cohort": a.cohort, "residents": a.residents, "builders": a.builders0,
                 "stone_class": a.site_cls, "n_faces": len(a.faces),
                 "start_season": a.start_season, "finish_season": a.finish_season, "years": yrs}
            for lab in self.labels:
                r[f"mh_{lab}"] = a.mh[lab]
            r["mh_total"] = sum(a.mh[lab] for lab in self.labels)
            r["mh_own"] = a.mh_own
            r["mh_by_helpers"] = a.mh_helpers
            r["mh_given"] = sum(a.mh_given.values())
            for s in ("quarry", "dress", "transport", "build", "helper_walk"):
                r[f"mh_given_{s}"] = a.mh_given[s]
            r.update(n_help_received=a.n_help_recv, n_help_given=a.n_help_given, n_requests=a.n_requests,
                     n_relay_towers=a.n_relay_towers, n_imitations=a.n_imitations, n_explorations=a.n_explore,
                     n_relay_made=len(a.relay_made), n_towers_started=len(a.face_log),  # ADD-4 S1
                     n_faces_used=len(a.used_faces), skill_quarry=a.skill["quarry"], skill_dress=a.skill["dress"],
                     skill_build=a.skill["build"], defector=int(a.defector))
            if self.w3:  # wave 3 (C70): not in mh_total: repairs; breakouts of received help: levy, master
                r.update(mh_repair=a.w3.mh_repair, mh_levy=a.w3.mh_levy, mh_master=a.w3.mh_master,
                         n_units=len(a.w3.units), builders_final=a.builders)
            rows.append(r)
            for (h, stage, kind), v in sorted(a.edges.items()):
                edges.append((h, i, stage, kind, v))
            for j, v in sorted(a.trust.items()):
                trust.append((i, j, v))
        allr = self.comm.gather((rows, edges, trust), root=0)
        # reporting only (D034): per-tower face use, gathered separately so sites.csv is unchanged
        flog = [(self.agents[i].UID,) + rec for i in sorted(self.agents) for rec in self.agents[i].face_log]
        allf = self.comm.gather(flog, root=0)
        # SCENARIOS.md section 22 extras (C33), gathered separately so sites.csv is unchanged
        s22 = [(i, self.agents[i].finish_t, self.agents[i].tonnes) for i in sorted(self.agents)]
        if self.w3:  # wave 3: per-site switch columns of section 22 (C70)
            self.w3_cols = {i: mw3.s22_columns(self.agents[i]) for i in sorted(self.agents)}
            self.w3_island = mw3.island_extras(self)
        alls = self.comm.gather(s22, root=0)
        # ADD-7b diagnostic only (diag_add7b_seedNNN.json): completed credited stage tasks with > 1 helper
        mh = [(i, s, n) for i in sorted(self.agents) for s, n in sorted(self.agents[i].n_multi_helper.items()) if n]
        allm = self.comm.gather(mh, root=0)
        hr = [(i, s, n) for i in sorted(self.agents) for s, n in sorted(self.agents[i].n_hov_remainder.items()) if n]
        allh = self.comm.gather(hr, root=0)
        wt = [(i, self.agents[i].n_wait_seasons) for i in sorted(self.agents) if self.agents[i].n_wait_seasons]
        allw = self.comm.gather(wt, root=0)
        if self.rank == 0:
            self.face_use = sorted(r for x in allf for r in x)
            self.s22 = sorted(r for x in alls for r in x)
            mh = sorted(r for x in allm for r in x)
            by_stage = {}
            for (_i, s, n) in mh:
                by_stage[s] = by_stage.get(s, 0) + n
            self.diag_add7b = {"tasks_multi_helper": sum(by_stage.values()), "by_stage": by_stage,
                               "sites": [[int(i), s, int(n)] for (i, s, n) in mh]}
            # handover: a handed-over stage task the helper left unfinished (its days ran out) went back to the owner
            hr = sorted(r for x in allh for r in x)
            hby = {}
            for (_i, s, n) in hr:
                hby[s] = hby.get(s, 0) + n
            self.diag_add7b["handover_remainder_to_owner"] = {
                "count": sum(hby.values()), "by_stage": hby, "sites": [[int(i), s, int(n)] for (i, s, n) in hr]}
            # addendum j diagnostic: seasons in which a started, unfinished site had no MH on its open tasks (it
            # waited for a help part queued behind its helper's earlier work; C91)
            wt = sorted(r for x in allw for r in x)
            self.diag_add7b["addj_waiting_site_seasons"] = {"count": int(sum(n for _i, n in wt)),
                                                           "sites": [[int(i), int(n)] for (i, n) in wt]}
        if self.rank != 0:
            return None
        rows = sorted([r for x in allr for r in x[0]], key=lambda r: r["idx"])
        edges = sorted(e for x in allr for e in x[1])
        trust = sorted(t for x in allr for t in x[2])
        return rows, edges, trust
