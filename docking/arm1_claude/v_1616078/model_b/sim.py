"""Engine B island schedule for one seed: cohorts (19.1), sites (19.2-19.6), inter-site help (19.4).

Clock: global working hours T (day d = [(d-1) H, d H), H = time.hours_per_day). A site finishing at T finishes on
day ceil(T / H). Inter-site help is settled at the end of each day: the sites that finished that day, in site
index order, send their cooperators (and helpers absorbed earlier) to the nearest started site not finished by
the end of that day, within help_radius_m; they join at the next morning (T = d H) as free cooperators. A site
that receives helpers is re-simulated from its start with the extra joins (the kernel is deterministic, so its
history before the join is unchanged) (B13).
"""
from __future__ import annotations

import heapq
import math

import numpy as np

from . import site as S
from .params import load_ph_per_t

_E_I = np.zeros(0, dtype=np.int64)
_E_F = np.zeros(0, dtype=np.float64)


class SiteRun:
    __slots__ = ("idx", "B", "n_blocks", "stone_kg", "n_coop", "n_splits", "n_pieces", "crew", "mass", "hh",
                 "pool", "q", "dr", "build", "lift", "hoist", "ox_h", "t0", "joins", "t_fin", "mh_tr", "finished",
                 "n_helpers", "walk_mh", "absorbed", "start_day")


class IslandB:
    def __init__(self, p, spec, sites, seed, neighbours=None):
        self.p, self.spec, self.sites, self.seed = p, spec, sites, seed
        self.H = float(p["time"]["hours_per_day"])
        self.nb = neighbours  # list (per site index) of (d_eff_m, j) sorted, within the help radius
        self.help = bool(p["daybased"]["inter_site_help"])
        self.hoist_pp_m = float(p["stages"]["lever_ph_per_block_course"]) / float(p["stages"]["geometry"]["course_height_m"])
        self.walk_ms = float(p["transport"]["return_walk_ms"])
        self.split_mh = float(p["stages"]["split_cost_mh"])
        self.load_ph_t = load_ph_per_t(p)  # ADD-4 L3: 0 unless add4.load_per_tonne
        self.uidn = [S.uid_int(u) for u in sites["UID"]]
        self.towers = sites["TWR_N"].astype(int).to_numpy()

    # ------------------------------------------------------------------ one site
    def prepare(self, i, t0, keep_pieces):
        p, sp = self.p, self.spec
        r = SiteRun()
        r.idx = i
        mf = float(sp["mf"].iat[i])
        target = float(sp["target_t"].iat[i]) * 1000.0 * mf
        B, masses, coop, _ = S.site_draws(p, self.seed, self.uidn[i], self.towers[i], target, mf)
        hh = S.households(coop, int(p["daybased"]["household_size"]))
        n_coop = int(coop.sum())
        maxcrew = max(n_coop, int(hh.max()) if len(hh) else 0)
        oxen = bool(sp["oxen"].iat[i])
        pm, crew, nsp = S.pieces(p, masses, float(sp["pull"].iat[i]), maxcrew, bool(sp["sea"].iat[i]), oxen)
        r.B, r.n_blocks, r.stone_kg, r.n_coop, r.n_splits, r.n_pieces = B, len(masses), float(masses.sum()), n_coop, nsp, len(pm)
        r.q, r.dr, r.build = float(sp["q"].iat[i]), float(sp["dr"].iat[i]), float(sp["build"].iat[i])
        r.lift = float(sp["lift_fixed"].iat[i]) + float(sp["lift_pp"].iat[i]) * len(pm)
        r.hoist = self.hoist_pp_m * float(sp["hoist_m"].iat[i]) * len(pm)
        r.pool = r.q + r.dr + r.build + r.lift + nsp * self.split_mh + r.hoist
        trip = float(sp["trip"].iat[i])
        r.ox_h = 0.0
        if oxen:  # oxen pieces = blocks; ADD-4 L3: the team's loading time (load MH / men per team) is ox time too
            y = S.yokes(p, masses, float(sp["mu"].iat[i]))
            ox = p["daybased"]["oxen"]
            r.ox_h = float(np.sum(ox["oxen_per_yoke"] * y * (trip + self.load_mh(masses) / ox["men_per_team"])))
        r.crew = crew if keep_pieces else None
        r.mass = pm if keep_pieces else None
        r.hh = hh
        r.t0 = t0
        r.joins = []
        r.n_helpers, r.walk_mh, r.absorbed = 0, 0.0, 0
        self._run(r, crew, pm)
        return r

    def _run(self, r, crew=None, mass=None):
        crew = r.crew if crew is None else crew
        mass = r.mass if mass is None else mass
        # ADD-4 L1: rails are laid first, by all B builders, before the first trip (lay MH booked to transport)
        lay = float(self.spec["lay_mh"].iat[r.idx]) if "lay_mh" in self.spec else 0.0
        ts = r.t0 + lay / r.B
        jt = np.array([max(j[0], ts) for j in r.joins], dtype=np.float64)
        jn = np.array([j[1] for j in r.joins], dtype=np.int64)
        t, mh, fin, _, _ = S.simulate_load(crew, mass, float(self.spec["trip"].iat[r.idx]), self.load_mh(mass),
                                           r.hh, r.n_coop, r.pool, ts, jt, jn, self.t_max, _E_I, _E_F, _E_I)
        r.t_fin, r.mh_tr, r.finished = float(t), float(mh) + lay, bool(fin)

    def load_mh(self, mass):
        """ADD-4 L3: load + unload person-hours per piece = load_ph_per_t x tonnes (0 unless add4.load_per_tonne)."""
        return self.load_ph_t * np.asarray(mass, dtype=np.float64) / 1000.0

    def finish_day(self, T):
        return int(math.ceil(T / self.H - 1e-9))

    # ------------------------------------------------------------------ island
    def run(self):
        p = self.p
        N = len(self.sites)
        pf = p["time"]["phase_frac"]
        if pf is None:
            cohorts = [np.arange(N)]
        else:
            k = int(round(1.0 / float(pf)))
            order = np.random.default_rng([self.seed, int(p["daybased"]["phase_stream"])]).permutation(N)
            cohorts = [np.sort(order[(j * N) // k:((j + 1) * N) // k]) for j in range(k)]
        self.phased = pf is not None
        self.t_max = float(p["daybased"]["safety_days"]) * len(cohorts) * self.H
        self.cohort_of = np.zeros(N, dtype=np.int64)
        self.runs = [None] * N
        start_day = 1
        self.finished_all = True
        for c, members in enumerate(cohorts):
            self.cohort_of[members] = c
            t0 = (start_day - 1) * self.H
            runs = {}
            for i in members:
                r = self.prepare(int(i), t0, keep_pieces=self.help)
                r.start_day = start_day
                runs[int(i)] = r
            if self.help:
                self._help(runs)
            for i, r in runs.items():
                if self.help:
                    r.crew = r.mass = None
                self.runs[i] = r
            if not all(r.finished for r in runs.values()):
                self.finished_all = False
                break
            start_day = max(self.finish_day(r.t_fin) for r in runs.values()) + 1
        return self

    def _help(self, runs):
        """19.4 inter-site help within the started cohort (earlier cohorts are finished, later ones not started)."""
        fd = {i: (self.finish_day(r.t_fin) if r.finished else math.inf) for i, r in runs.items()}
        heap = [(fd[i], i) for i in runs]
        heapq.heapify(heap)
        done = set()
        while heap and heap[0][0] != math.inf:
            d = heap[0][0]
            batch = []
            while heap and heap[0][0] == d:
                _, i = heapq.heappop(heap)
                if i not in done and fd[i] == d:
                    batch.append(i)
            batch = sorted(set(batch))
            done.update(batch)
            changed = set()
            for i in batch:
                r = runs[i]
                g = r.n_coop + r.absorbed
                if g <= 0:
                    continue
                for dist, j in self.nb[i]:
                    if j in runs and j not in done:
                        tj = runs[j]
                        tj.joins.append((d * self.H, g))
                        tj.absorbed += g
                        tj.n_helpers += g
                        tj.walk_mh += g * dist / self.walk_ms / 3600.0
                        changed.add(j)
                        break
            for j in sorted(changed):
                r = runs[j]
                self._run(r)
                fd[j] = self.finish_day(r.t_fin) if r.finished else math.inf
                heapq.heappush(heap, (fd[j], j))

    # ------------------------------------------------------------------ outputs
    def rows(self, literature):
        out = []
        for i, r in enumerate(self.runs):
            if r is None:  # a later cohort never started (safety stop)
                continue
            fin = r.finished
            el = r.t_fin - r.t0 if fin else math.nan
            days = self.finish_day(r.t_fin) - r.start_day + 1 if fin else math.nan
            help_h = sum(n * (r.t_fin - t) for t, n in r.joins) if fin else math.nan
            mh_total = r.B * el + help_h + r.walk_mh if fin else math.nan
            row = {"UID": self.sites["UID"].iat[i], "TWR_N": int(self.towers[i]), "elapsed_h": el, "days": days,
                   "builders": r.B, "n_blocks": r.n_blocks, "stone_kg": r.stone_kg, "n_coop": r.n_coop,
                   "n_splits": r.n_splits, "n_helpers": r.n_helpers, "mh_total": mh_total,
                   "mh_transport": r.mh_tr, "mh_other": r.pool,
                   "mh_idle": _clean(mh_total - r.mh_tr - r.pool - r.walk_mh) if fin else math.nan,
                   "mh_help": help_h + r.walk_mh if fin else math.nan}
            if literature:
                row.update(mh_quarry=r.q, mh_dress=r.dr, mh_build=r.build, mh_lift=r.lift, ox_h=r.ox_h)
            if self.phased:
                row.update(phase=int(self.cohort_of[i]), start_day=int(r.start_day))
            row["finished"] = bool(fin)
            out.append(row)
        return out


def _clean(x, eps=1e-6):
    """Round-off of the MH identity (|x| < 1e-6 MH) is written as 0."""
    return 0.0 if abs(x) < eps else x
