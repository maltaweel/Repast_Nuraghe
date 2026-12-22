"""Engine A v2 (run-list spec, SCENARIOS.md 2026-11-04): task-chain island simulation.

Per tower the chain is quarry -> dress -> [track] -> transport (whole route or relay;
relay leg 1 may go to a helper) -> build -> [lift; folded into build on the tower-formula
base]. Communities request help per task (join or handover), acceptance by the trust
logit (or accept_fixed, or tie p_tie), trust/alliance updates, defectors, Q-learning per
tower over (face, req_quarry, req_dress, req_build, relay, track), imitation, skill
curve b, setup man-hours on fresh quarry regions. MH accounting per SCENARIOS.md 22 and
D-030: mh_total = mh_own + mh_received + mh_walk + mh_setup + mh_track; stage columns
book all work on the stage (own + received); stage columns exclude setup/track/walk;
mh_repair and switch extras are booked separately when their families land.

Bases:
- tech_rules=none (tower-formula base, SCENARIOS.md 3): Webster stages at source day
  lengths (quarry 2,500 / dress 10,400 / build+lift 5,600 MH per tower), blocks mf=1,
  routes priced at mu 0.3 (k-best faces), crews at transport.pull_kg_per_person, no
  rails rule, unphased start_rate or cohorts, safety stop time.max_seasons.
- tech_rules on (headline): per-site literature stages via model.blocks (joints/scree,
  dress tiers, stair/lever lift, density mf, hardness, within-site learning), land trips
  by the dry/rails rule and sea faces verbatim from the reference sea table (D-026).

Micro-choices the spec leaves open are FREE and logged in DECISION_LOG.md (D-030/D-033).
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import params as P
from . import blocks as B
from . import networks as NET

ROOT = Path(__file__).resolve().parents[2]
STAGES = ("quarry", "dress", "transport", "build", "lift")
INF = float("inf")
GRID_W = 4808   # shared 30 m grid width (DEM columns; kbest paths are cell indices)

# SCENARIOS.md 14 switch constants
VAULT_DRESS_PH_M3 = 59.5    # 14.1: Boswinkel 2021: 120-121, Table 7.8 midpoint
MORTAR_MH_PER_M3 = 6.91     # 14.6: dig 4.2 (GEN 68, Turner 2018) + mixing/water 2.0
                            # (ASSUMPTION) + carry 0.71 (GEN 78)
MUDBRICK_PH_M3 = 8.91       # 14.9: dig 4.2 (GEN 68/Turner 2018) + moulding 4.0
                            # (ASSUMPTION) + carry 0.71 (GEN 78)
FOUND_FOOTPRINT_M2 = 113.1  # 14.5: the 12 m base footprint (FREE geometry)
FOUND_PH_M3 = 4.91          # 14.5: dig 4.2 (GEN 68) + carry 0.71 (GEN 78, 205)


# ---------------------------------------------------------------- faces & context
@dataclass
class Face:
    k: int
    region: int
    C30: float
    L: float
    qx: float = 0.0            # quarry point (straight-line walk distances)
    qy: float = 0.0
    sea: bool = False
    trip_h: float | None = None  # verbatim reference trip (sea rows, D-026)
    land_t: float = 0.0          # OP072-F5: sea option's land-leg time (h)
    boat_t: float = 0.0          # OP072-F5: boat-leg time (h)
    hoist_m: float = 0.0         # OP072-F29: cliff hoist height (m)
    C38: float = np.nan         # re-priced route costs (kbest rows); NaN on fallback
    C01: float = np.nan


class Context:
    """Per-cell static data shared by every seed (loaded once per process)."""

    def __init__(self, p: dict, frame: pd.DataFrame):
        self.p = p
        self.frame = frame.reset_index(drop=True)
        self.n = len(self.frame)
        # F28: the people sea table (helpers' shorter journeys), read once per
        # process; (src_uid, tgt_uid) -> the shorter of t_sea_h + t_walk_h. A
        # header-only file is a valid empty table.
        self.people_sea: dict = {}
        _st = self.frame.attrs.get("sea_table")
        if _st:
            import csv
            import gzip
            _sp = Path(_st)
            _pp = _sp.parent / (_sp.name.replace("sites_haul_", "people_")[:-4]
                                + ".csv.gz")
            if _pp.is_file():
                with gzip.open(_pp, "rt") as _f:
                    for _r in csv.DictReader(_f):
                        try:
                            _t = float(_r["t_sea_h"] or 0.0) + \
                                float(_r["t_walk_h"] or 0.0)
                        except (ValueError, TypeError):
                            continue
                        _k = (_r["src_UID"], _r["tgt_UID"])
                        if _k not in self.people_sea or _t < self.people_sea[_k]:
                            self.people_sea[_k] = _t
        # Gate fix (5 Nov): stones7 rows load their own k-best faces (the
        # headline table's faces differ for 1,803 sites)
        _s7 = os.environ.get("NURAGHE_STONES7") == "1"
        kb = ROOT / ("data/used/haul_kbest_stones7.csv" if _s7
                     else "data/used/haul_kbest.csv")
        self.kbest = pd.read_csv(kb) if kb.is_file() else None
        self._kbest_groups = (dict(tuple(self.kbest.groupby("uid")))
                              if self.kbest is not None else {})
        self.coords = np.c_[self.frame["x"].to_numpy(), self.frame["y"].to_numpy()]
        self.towers = self.frame["towers"].to_numpy(dtype=int)
        self.uids = self.frame["uid"].tolist()
        self.uid_ints = self.frame["uid_int"].astype(int).tolist()
        self.types = self.frame["type"].astype(str).tolist()
        self.stone_classes = self.frame["stone_class"].astype(str).tolist()
        self.on_outcrop = (self.frame["on_outcrop"].to_numpy(dtype=bool)
                           if "on_outcrop" in self.frame else np.zeros(self.n, bool))
        self.trip_h = (self.frame["trip_h"].to_numpy(dtype=float)
                       if "trip_h" in self.frame else np.full(self.n, np.nan))
        self.mode = (self.frame["mode"].astype(str).to_numpy()
                     if "mode" in self.frame else np.full(self.n, "land"))
        # OP072-F5/F29: the sea option's own leg times and hoist (mode=sea rows)
        self.sea_land_t = np.zeros(self.n)
        self.sea_boat_t = np.zeros(self.n)
        self.sea_hoist_m = np.zeros(self.n)
        if "haul_flatm_1" in self.frame:
            tr0 = p["transport"]
            C12 = (self.frame["haul_flatm_1"].clip(lower=tr0["min_haul_flatm"])
                   + self.frame["haul_flatm_2"].clip(lower=tr0["min_haul_flatm"]))
            L12 = (self.frame["haul_m_1"].clip(lower=tr0["min_haul_flatm"])
                   + self.frame["haul_m_2"].clip(lower=tr0["min_haul_flatm"]))
            land_t = (C12 / tr0["drag_speed_ms"] / 3600.0
                      + L12 / tr0["return_walk_ms"] / 3600.0
                      + 2.0 * p["sea"]["transfer_h"])
            bf = p["derived"].get("boat_factor", 0.5)
            boat_t = (bf * 2.0 * self.frame["sea_km"] * 1000.0
                      / (p["sea"]["sea_kn"] * p["sea"]["knot_ms"]) / 3600.0
                      if p["sea"].get("sea_kn") else 0.0)
            sea_mask = self.mode == "sea"
            self.sea_land_t = np.where(sea_mask, land_t, 0.0)
            self.sea_boat_t = np.where(sea_mask, boat_t, 0.0)
            self.sea_hoist_m = np.where(sea_mask, self.frame["hoist_a_m"].fillna(0.0)
                                        .to_numpy(dtype=float), 0.0)
        self.quarry_region = (self.frame["quarry_region"].to_numpy()
                              if "quarry_region" in self.frame
                              else np.full(self.n, -1))
        self.C30 = (self.frame["C30"].fillna(self.frame["haul_flatm"]).to_numpy(dtype=float)
                    if "C30" in self.frame else self.frame["haul_flatm"].to_numpy(float))
        self.Lm = (self.frame["L_real_m"].fillna(100.0).to_numpy(dtype=float)
                   if "L_real_m" in self.frame else np.full(self.n, 100.0))
        # A3 (addendum 3): the site's OWN mu-0.38 route length for the rails and
        # near-site rules; falls back to L_real_m where the mu-0.38 build has no row
        if "L38" in self.frame:
            l38 = self.frame["L38"].to_numpy(dtype=float)
            self.L38 = np.where(np.isfinite(l38), l38, self.Lm)
        else:
            self.L38 = self.Lm
        self.C38f = (self.frame["C38"].fillna(self.frame["haul_flatm"]).to_numpy(dtype=float)
                     if "C38" in self.frame else self.frame["haul_flatm"].to_numpy(float))
        if "quarry_x_25832" in self.frame:
            self.qx = self.frame["quarry_x_25832"].to_numpy(dtype=float).copy()
            self.qy = self.frame["quarry_y_25832"].to_numpy(dtype=float).copy()
        else:
            self.qx = self.coords[:, 0].copy()   # no sourcing coords: the site cell
            self.qy = self.coords[:, 1].copy()
        nanq = ~(np.isfinite(self.qx) & np.isfinite(self.qy)) \
            | ((self.qx == 0.0) & (self.qy == 0.0))
        if nanq.any():   # min-haul/local-quarry rows have no quarry point (gate
            self.qx[nanq] = self.coords[nanq, 0]   # fix: (0,0) is missing too)
            self.qy[nanq] = self.coords[nanq, 1]
        self.C01f = (self.frame["C01"].fillna(self.frame["haul_flatm"]).to_numpy(dtype=float)
                     if "C01" in self.frame else self.frame["haul_flatm"].to_numpy(float))
        from scipy.spatial import cKDTree
        self.tree = cKDTree(self.coords)
        self.neighbours = self.tree.query_ball_point(self.coords, p["cooperation"]["R_m"])
        # OP070: pair distances once, not per ask round
        self.neigh_d = [{} for _ in range(self.n)]
        for i in range(self.n):
            ci = self.coords[i]
            for j in self.neighbours[i]:
                self.neigh_d[i][j] = float(np.hypot(ci[0] - self.coords[j][0],
                                                    ci[1] - self.coords[j][1]))
        self.ties = NET.build_tie_sets(
            p, self.coords, self.towers.astype(float),
            {u: i for i, u in enumerate(self.uids)}) if p.get("networks", {}).get("on") else None
        self.paths = None
        _paths_npz = ROOT / ("data/used/haul_paths_stones7.npz" if _s7
                             else "data/used/haul_paths.npz")
        if _paths_npz.is_file():
            z = np.load(_paths_npz)
            # keep the kind::uid keys: consumers index ctx.paths["offs::<uid>"] etc.
            self.paths = {k: z[k] for k in z.files}
        # 11 food switches: load the catchment table only when a row uses it
        self.food_sw = None
        self.food_ha = None
        sw = p.get("switch", {}) or {}
        for key in ("food_cap", "feast_attract"):
            if sw.get(key):
                self.food_sw = (key, sw[key])
                break
        if self.food_sw:
            # the row value carries a logical "food/" prefix; the spec's own input
            # lines place the tables directly in data/inputs/extra/
            cf = Path(str(self.food_sw[1]["catchment_file"])).name
            fdf = pd.read_csv(ROOT.parent / "data/inputs/extra" / cf)
            self.food_ha = {str(r["UID"]): {c[3:]: float(v) for c, v in r.items()
                                            if c.startswith("ha_")}
                            for _, r in fdf.iterrows()}
        # 14.11 bichrome: contrast-outcrop distances only when a row uses them
        self.bichrome = None
        if sw.get("bichrome"):
            bdf = pd.read_csv(ROOT.parent / "data/inputs/extra/site_bichrome_dist.csv")
            self.bichrome = {str(r["UID"]): (float(r["dist_basalt_m"]),
                                             float(r["dist_limestone_m"]))
                             for _, r in bdf.iterrows()}

    def faces_of(self, i: int, sea_on: bool) -> list[Face]:
        faces: list[Face] = []
        if not hasattr(self, "_face_rows"):   # OP070: parsed once per process
            self._face_rows = {}
            for uid, g in self._kbest_groups.items():
                g = g.sort_values("k")
                self._face_rows[uid] = [
                    (int(r["k"]), int(r["region"]), float(r["C30"]),
                     float(r["L_real_m"]),
                     float(r["qx"]) if pd.notna(r["qx"]) else np.nan,
                     float(r["qy"]) if pd.notna(r["qy"]) else np.nan,
                     float(r["C38"]), float(r["C01"])) for _, r in g.iterrows()]
        g = self._face_rows.get(self.uids[i])
        if g is not None:
            for (k_, reg, c30, L_, qx_, qy_, c38, c01) in g:
                # Gate fix (5 Nov): island sites' k-best rows carry empty quarry
                # coords; a (0, 0) or NaN point put helper walks at the map
                # origin. The local quarry is the site's own location.
                if not (np.isfinite(qx_) and np.isfinite(qy_)) \
                        or (qx_ == 0.0 and qy_ == 0.0):
                    qx_, qy_ = float(self.coords[i][0]), float(self.coords[i][1])
                faces.append(Face(k_, reg, c30, L_, qx_, qy_, C38=c38, C01=c01))
        else:  # winner-only fallback (passed haul table scalars)
            c38 = float(self.C38f[i])
            c01 = float(self.C01f[i])
            faces.append(Face(0, 100000000 + self.uid_ints[i], float(self.C30[i]),
                              float(self.Lm[i]),
                              qx=float(self.qx[i]), qy=float(self.qy[i]),
                              C38=c38, C01=c01))
        if sea_on and self.mode[i] == "sea" and np.isfinite(self.trip_h[i]):
            # OP072-F4: only mode=sea rows carry a sea face (land rows never did in
            # the reference); F37: its region is the sea table's quarry_region
            qr = int(self.quarry_region[i]) if np.isfinite(self.quarry_region[i]) \
                else -2
            # OP121-2: the sea face's quarry point comes from the sea table's
            # quarry_x/quarry_y (SC:183) - never the (0, 0) dataclass default
            sqx = float(self.frame["quarry_x"].iloc[i]) \
                if "quarry_x" in self.frame.columns and \
                np.isfinite(self.frame["quarry_x"].iloc[i]) else self.coords[i][0]
            sqy = float(self.frame["quarry_y"].iloc[i]) \
                if "quarry_y" in self.frame.columns and \
                np.isfinite(self.frame["quarry_y"].iloc[i]) else self.coords[i][1]
            faces.append(Face(len(faces), qr, 0.0, 0.0, sea=True,
                              trip_h=float(self.trip_h[i]),
                              land_t=float(self.sea_land_t[i]),
                              boat_t=float(self.sea_boat_t[i]),
                              hoist_m=float(self.sea_hoist_m[i]),
                              qx=sqx, qy=sqy))
        return faces


# ---------------------------------------------------------------- communities
@dataclass
class Task:
    stage: str          # quarry/dress/track/transport/build/lift
    tower: int
    mh: float           # total MH at the performer's skill (recomputed on handover)
    done: float = 0.0
    raw_rule: float | None = None  # F8: discountable rule MH (None = not rule-priced);
    #   mh prices at tower start as raw_rule x min(skill, learning^t) + flat_mh, and
    #   re-prices at the helper's skill on handover (PM:172, never both discounts)
    flat_mh: float = 0.0           # F8: undiscounted adds (D-038 site-level terms)
    skill_only: bool = False       # SC:99: tower-formula base prices at the skill
    #   curve ONLY (no (1-rate)^t learning, even when learning_on)
    block_slice: tuple = None     # (start, end) into masses for transport tasks
    face: int = -1
    relay: float = 0.0
    delegated: int = -1           # community idx performing it (handover), else -1
    asked: bool = False
    payers: list = field(default_factory=list)    # track task
    hands: list = field(default_factory=list)     # join helpers (j, hands)
    own_mh: float = 0.0           # owner-party MH booked on this task
    setup_done: bool = False
    walk_mh: float = 0.0
    leg1_helper: int = -1
    leg1_mh: float = 0.0
    leg1_walk: float = 0.0
    leg1_asked: bool = False
    cells_new: list = field(default_factory=list)  # track task: cells this task tracks
    repair: bool = False           # 13 collapse repair: no help, mh_repair bucket
    mh_key: str = ""               # when set, work books to this mh bucket, not stage
    solo: bool = False             # no help: request rounds skipped
    fill_carry: bool = False       # 14.7 rubble carry: priced at start from aux tonnes
    aux: float = 0.0               # rubble tonnes for a fill_carry task
    levy_j: int = -1               # 15.1: the levied community on this task, once
    lintel: bool = False           # 14.10 lintel move: own ask/wait state machine
    lintel_wait: int = 0           # seasons waited for enough hands
    lintel_helpers: list = field(default_factory=list)   # committed (j, party)
    needs_master: bool = False     # 15.2: vault part waits for a master mason
    holds_master: bool = False
    queued: bool = False
    help_mh: float = 0.0           # 7b: cumulative helper hours on this task
    help_by: dict = field(default_factory=dict)   # 7b: helper idx -> its hours


def _award_stage_credit(comms, c: "Community", task: "Task") -> None:
    """Addendum 7b: each completed stage of a tower (quarry, dress, build)
    earns exactly ONE +1 credit, to ONE community - the helper when it
    contributed more hands-hours (f > 0.5) or took the whole handover, else
    the owner. specialisation=false (SC:169): the credit exists only when the
    owner wins; a helper win credits nobody, and the owner's own credits
    still count. Lift and mason vault never credit; repairs are not
    construction stages. Extra units are towers: their stages credit the
    same way."""
    if task.repair or task.mh_key == "masons" \
            or task.stage not in ("quarry", "dress", "build"):
        return
    co = (c.p.get("cooperation", {}) or {})
    helper_wins = task.help_mh > task.own_mh
    if helper_wins:
        if not co.get("specialisation"):
            return                 # helper won, specialisation off: nobody
        j = max(task.help_by, key=task.help_by.get) if task.help_by \
            else task.delegated
        jc = comms[j] if j is not None and j >= 0 else None
        if jc is not None:
            jc.skill_help[task.stage] = jc.skill_help.get(task.stage, 0.0) + 1.0
    else:
        c.skill_own[task.stage] = c.skill_own.get(task.stage, 0.0) + 1.0


@dataclass
class Community:
    idx: int
    towers: int
    builders: int
    faces: list = field(default_factory=list)
    masses: np.ndarray = None
    tower_of: np.ndarray = None
    tonnes: float = 0.0
    p: dict = None
    # skill counters (towers-equivalent per stage)
    skill_own: dict = field(default_factory=dict)
    skill_help: dict = field(default_factory=dict)
    # Q tables
    q_face: np.ndarray = None
    q_req: dict = field(default_factory=dict)
    q_relay: np.ndarray = None
    q_track: np.ndarray = None
    # per-tower chosen actions (face, req_q, req_d, req_b, relay, track)
    act: dict = field(default_factory=dict)
    # tasks & progress
    tasks: list = field(default_factory=list)
    ti: int = 0                    # index of the current task
    busy: bool = False             # party away on a handover
    last_tower_cost_t: float = INF  # own MH per tonne of the last finished tower
    # accounting
    mh: dict = field(default_factory=dict)
    started: int = -1
    finished: int = -1
    phase: int = 0
    defector: bool = False
    opened: set = field(default_factory=set)
    received_from: set = field(default_factory=set)  # communities that helped me
    allies_now: set = field(default_factory=set)   # allied communities this season
    tie_refusals: dict = field(default_factory=dict)  # (i, j) -> refusal count
    tie_removed: set = field(default_factory=set)     # ties dropped by tie_loss_refusals
    # 10 build-order unit cohorts (headline rows leave t_release None: nothing parked)
    t_release: int | None = None      # towers >= t_release wait for their unit's cohort
    release_season: int = -1          # season the latest unit released
    B0: int = -1                      # drawn party, before an addition_crew_factor swap
    task_start: dict = field(default_factory=dict)   # tower -> first task index
    _type_cost: tuple | None = None   # 10.2 (volume mult, height mult) or None
    # 13 maintenance
    towers_built: int = 0
    finished_first: int = -1          # first completion season (reported finish)
    # OP064-10: per-tower haul pieces (sea faces cut blocks; the lift counts pieces)
    tower_pieces: dict = field(default_factory=dict)
    tower_cuts: dict = field(default_factory=dict)
    pieces_of: dict = field(default_factory=dict)   # R7: pieces per tower (n_pieces)
    tonnes_of: dict = field(default_factory=dict)   # OP271-7: own tonnes per
                                                    # tower/unit task
    residents: int | None = None      # OP064-11: current residents (redrawable)
    builders_fixed: bool = False      # builders_rule=fixed: residents redraw skips

    def skill(self, stage: str) -> float:
        b = self.p["cooperation"]["b"]
        if b == 1.0:
            return 1.0
        # Addendum 7: ONE count per community and stage - own work and help add
        # to the same n (SC:169: a tower adds 1 as owner or as helper); no
        # separate counts, no max. A tower still counts once per community and
        # stage per tower (A1: lifts add no credit)
        n = self.skill_own.get(stage, 0.0) + self.skill_help.get(stage, 0.0)
        return (1.0 + n) ** math.log2(b)


def _disc(c: Community, stage: str, tower: int) -> float:
    """F8 (PM:172): the cost multiplier is min(skill, learning^t), never both.
    SP-22 (addendum k, OP245): lift is priced at the UNDISCOUNTED rate under
    every lift rule - the learning factor (PM:23) and skill (PM:173) apply to
    quarrying, dressing and building only, never to lift (supersedes F32)."""
    if stage == "lift":
        return 1.0
    st = c.p["stages"]
    rate = st["learning_rate"] if st["learning_on"] else 0.0
    return min(c.skill(stage), (1.0 - rate) ** tower)


def _factor(c: Community, task: Task, stage: str, tower: int) -> float:
    """Pricing factor for a rule task. Tech path: the full min(skill, learning^t)
    (_disc). Tower-formula base (task.skill_only, SC:99): the skill curve ONLY -
    no (1-rate)^t, even when learning_on. SP-22 (addendum k): lift never takes
    a discount, so a lift task prices at 1.0 on every path."""
    if stage == "lift":
        return 1.0
    if getattr(task, "skill_only", False):
        return c.skill(stage)
    return _disc(c, stage, tower)


def _skill_credit_stage(task: Task) -> str | None:
    """The stage a completed task credits toward the skill curve, or None when
    it must not credit at all. PM:173: a tower counts once - the walling is the
    tower's credit, so a lift (owner work, handed-over helper work, or join
    help) adds no second build credit."""
    if task.stage == "lift":
        return None
    return task.stage


# ---------------------------------------------------------------- setup
def _type_cost_fac(p: dict, type_str: str) -> tuple | None:
    """10.2 switch.type_cost: exact TYPE match -> (volume mult, height mult), else None."""
    tc = (p.get("switch", {}) or {}).get("type_cost") or {}
    fac = tc.get(type_str)
    return (float(fac["volume"]), float(fac["height"])) if fac else None


def _mudbrick_sb(p: dict) -> float | None:
    """14.9: stone share sb = the solid-frustum volume of the top h m / total cone."""
    mb = (p.get("switch", {}) or {}).get("mudbrick")
    if not mb:
        return None
    g = p["stages"]["geometry"]
    rb, rt, H = (g["base_diam_m"] / 2.0, g["top_diam_m"] / 2.0,
                 g["tower_height_m"])
    h_m = float(mb["h_m"])
    r_at = rb + (rt - rb) * (H - h_m) / H          # radius where the brick top starts
    v_top = math.pi / 3.0 * (r_at ** 2 + r_at * rt + rt ** 2) * h_m
    v_all = math.pi / 3.0 * (rb ** 2 + rb * rt + rt ** 2) * H
    return min(1.0, max(0.0, v_top / v_all))


def food_production(ha: dict, fp: dict) -> float:
    """11: P = sum_c ha_c x arable_c x cropped x net_yield
    + sum_{c != water} ha_c x (1 - arable_c) x pasture_kg_ha."""
    ar = fp["arable_share"]
    cropped, ny, pa = (float(fp["cropped_share"]), float(fp["net_yield_kg_ha"]),
                       float(fp["pasture_kg_ha"]))
    tot = 0.0
    for cls, ha_c in ha.items():
        share = float(ar.get(cls, 0.0))
        tot += ha_c * share * cropped * ny
        if cls != "water":
            tot += ha_c * (1.0 - share) * pa
    return tot


def food_cap_of(ha: dict, fp: dict, season_days: int) -> int:
    """11.1: cap = max(min_hands, floor(surplus_share x P / (ration_kg x season_days)))."""
    Pf = food_production(ha, fp)
    return max(int(fp["min_hands"]),
               math.floor(float(fp["surplus_share"]) * Pf
                          / (float(fp["ration_kg"]) * season_days)))


def feast_z_bonus(c: Community, p: dict) -> float:
    """11.2: + beta4 x surplus_t of the asking community, 0 when feast is off."""
    st = getattr(c, "_surplus_t", None)
    if st is None:
        return 0.0
    return float(p["switch"]["feast_attract"]["beta4"]) * st


def build_tasks(c: Community, ctx: Context, seed: int, tech_rules: bool) -> None:
    """Per-tower task chain at the site's own skill (handover recomputes mh later)."""
    p = c.p
    co = p["cooperation"]
    tracks_on = bool(co.get("tracks"))
    T = c.towers
    sts = None
    flat: list[dict] | None = None    # F8: per-tower undiscounted adds (D-038 terms)
    if tech_rules:
        sw = p.get("switch", {}) or {}
        sts = [tower_stage_hours(c, t) for t in range(T)]   # F8: raw, undiscounted
        flat = [dict() for _ in range(T)]
        stg = p["stages"]
        sw = p.get("switch", {}) or {}
        vol0 = p["derived"]["stone_m3_per_tower"]     # 565.8 m3 (Webster density)
        # 14.6 mud mortar: build += m x vol x 6.91 with vol = 565.8 x TWR_N; the
        # formula is site-level, booked once on tower 0 (D-038), undiscounted (F8)
        if sw.get("mortar"):
            flat[0]["build"] = flat[0].get("build", 0.0) + \
                float(sw["mortar"]["m"]) * vol0 * T * MORTAR_MH_PER_M3
        # 14.1 vault dressing: x = v x vol x 59.5 x hard; dressing rule none ->
        # dress = x, else dress = max(site dress, x). OP245 item 10: the max
        # compares RAW quantities (SC:507 defines the dress quantity; the
        # discount is a pricing-time factor, not part of the quantity), and the
        # delta is dress work - it joins the dress stage on tower 0 (D-038
        # booking) so PM:23/PM:173 discount it exactly like the rest of the
        # stage (was: x raw compared against a learning-only-discounted sum,
        # delta booked flat)
        if sw.get("vault_dress"):
            hard = P.hardness(p, c._stone_class)
            x = float(sw["vault_dress"]["v"]) * vol0 * T * VAULT_DRESS_PH_M3 * hard
            dsum = sum(st["dress"] for st in sts)
            delta = x if dsum <= 0.0 else max(0.0, x - dsum)
            if delta > 0.0:
                sts[0]["dress"] += delta
        # 14.5 foundations: MH = 113.1 m2 x TWR_N x depth x 4.91 ph/m3, added once
        # to the first tower's quarry as an extra (help can join; never discounted)
        if sw.get("found"):
            mh_f = FOUND_FOOTPRINT_M2 * T * float(sw["found"]["depth_m"]) * FOUND_PH_M3
            flat[0]["quarry"] = flat[0].get("quarry", 0.0) + mh_f
            c.mh["found"] = mh_f
        # 14.9 mudbrick tops: the stone stages shrank above; the brick work adds
        # vol x sb x 8.91, booked once on tower 0 (D-038 site-level convention)
        sb_mb = _mudbrick_sb(p)
        if sb_mb is not None:
            flat[0]["build"] = flat[0].get("build", 0.0) + vol0 * T * sb_mb * MUDBRICK_PH_M3
        fl = sw.get("fill")
        if fl:
            # 14.7 rubble fill: stone stages shrink to (1-f) of the rule value
            # (fine-dressed sites keep the facing extra whole). OP245 item 7
            # (add.8 B, SC:562-563): the rubble f-terms are stage work - they
            # join the stage's BASE hours so the PM:23 learning and PM:173
            # skill discounts apply exactly as to the (1-f) rule part ("no
            # flat, undiscounted booking"; the old F8 flat term predated
            # addendum 8 B, the stage_rates precedent applies). The carry term
            # (SC:563) stays owner-only transport work.
            f_f = float(fl["f"])
            c._fill_f = f_f          # OP245 item 6: the L3 loading base reads it
            fine = T >= p["stages"]["dress_fine_min_towers"]
            webster_h = (p["stages"]["webster_md_per_tower_dress"]
                         * p["stages"]["webster_day_hours"]["dress"])
            facing_share = p["derived"]["facade_extra_ph_per_tower"] / \
                (webster_h + p["derived"]["facade_extra_ph_per_tower"])
            for t, st in enumerate(sts):
                st["quarry"] = st["quarry"] * (1.0 - f_f) + f_f * vol0 * 2.0
                st["build"] = st["build"] * (1.0 - f_f) + f_f * vol0 * 6.29
                if fine:
                    st["dress"] *= (1.0 - f_f) * (1.0 - facing_share) + facing_share
                else:
                    st["dress"] *= 1.0 - f_f
        cl = sw.get("clearance")
        if cl:
            # 14.8: budget Y x pi R^2 / 1e4 split over the neighbourhood (self incl.),
            # consumed tower by tower; scree-rate quarry, no hardness. OP245 item 7
            # (add.8 B, same principle as the fill f-terms): the scree share is
            # replaced stage work, so it joins the stage's base hours and takes the
            # pricing discount with the (1-s) rule part (no flat, undiscounted term)
            R_c = float(cl["R_m"])
            n_i = len(ctx.tree.query_ball_point(ctx.coords[c.idx], R_c))
            budget = float(cl["Y_t_ha"]) * math.pi * R_c ** 2 / 1e4 / n_i
            remaining = budget
            c._clear_shares = {}
            tps = c.tonnes / T
            for t in range(T):
                s_t = min(1.0, remaining / tps) if tps > 0 else 0.0
                c._clear_shares[t] = s_t
                remaining -= s_t * tps
                sts[t]["quarry"] = sts[t]["quarry"] * (1.0 - s_t) \
                    + s_t * vol0 * 2.0
        bc = sw.get("bichrome")
        if bc and c._stone_class in ("basalt", "limestone_marble"):
            # 14.11: share = b x phi, phi = min(1, outer face x 0.5 m / 565.8); the
            # contrast haul prices on the nearest contrast outcrop at 1.3 x straight
            # distance, slope ratio clipped from face 0's C/L.
            # SC:599: the contrast pair is basalt <-> limestone/marble only;
            # other stones draw no contrast stone at all (OP179 finding 5).
            g = p["stages"]["geometry"]
            rb, rt, H = g["base_diam_m"] / 2.0, g["top_diam_m"] / 2.0, g["tower_height_m"]
            face_m2 = math.pi * (rb + rt) * math.sqrt((rb - rt) ** 2 + H ** 2)
            share = min(1.0, float(bc["b"]) * min(1.0, face_m2 * 0.5 / vol0))
            d_bas, d_lime = ctx.bichrome[ctx.uids[c.idx]]
            contrast_m = d_lime if c._stone_class == "basalt" else d_bas
            trp = p["transport"]
            l3b = bool((p.get("switch", {}) or {}).get("l3_load_per_tonne"))
            Lc = max(trp["min_haul_flatm"], 1.3 * contrast_m)   # addendum 3: param floor
            f0 = c.faces[0]
            C0 = f0.C38 if np.isfinite(f0.C38) else c._C38
            ratio = min(3.0, max(1.0, C0 / max(f0.L, 1.0)))
            pull_c = (trp["f_person_kgf"] / trp["mu_long"]) if Lc > 1000.0 \
                else (trp["f_person_kgf"] / trp["mu_short"])
            trip_c = ((Lc * ratio) / trp["drag_speed_ms"] / 3600.0
                      + Lc / trp["return_walk_ms"] / 3600.0
                      + (0.0 if l3b else trp["load_unload_h"]))
            # OP271-8 (audit; supersedes the OP179-S23 composition as recorded
            # in 44d333b3 and 4e26c26e): the contrast haul carries NO L3
            # loading of its own - the return term loads the tower's tonnes
            # ONCE (add.8 A), the same convention item 2 applied to the
            # clearance share and M3 to the wet blend. The old term inside
            # blended the loading a second time downstream: the total was
            # (1 + sh_b) x rate x tonnes/T instead of rate x tonnes/T.
            c._bichrome_share = share
            c._bichrome_haul = {}
            for t in range(T):
                blk = np.where(c.tower_of == t)[0]
                mt = c.masses[blk[0]:blk[-1] + 1]
                c._bichrome_haul[t] = float((np.ceil(mt / pull_c) * trip_c).sum())
        elif bc:
            # SC:599: no contrast pair for this stone class
            c._bichrome_share = 0.0
            c._bichrome_haul = {}
        # 16.3 stage rates: replace-style (addendum 8 B): the replaced rate
        # changes the stage's BASE hours per tower, so the PM:173 skill
        # discount and the addendum 7 experience count apply exactly as to the
        # default rate - no flat, undiscounted delta booking (the old D-038
        # tower-0 delta was flat). vol = 565.8 m3 per tower.
        sr = sw.get("stage_rates") or {}
        if sr:
            stages = p["stages"]
            hard = P.hardness(p, c._stone_class)
            qj = sr.get("quarry_ph_m3") or {}
            jr = qj.get("joints_low") if isinstance(qj, dict) else None
            # SC:719 'sites on the joints rule only'; add.4 L2 (D-055) puts
            # every site on the joints rule, so on l2_bedrock_all rows the
            # override reaches the non-outcrop sites too (OP245 item 9)
            if jr is not None and (c._on_outcrop
                                   or bool(sw.get("l2_bedrock_all"))):
                for st in sts:
                    st["quarry"] = float(jr) * vol0 * hard
            br = sr.get("build_ph_m3")
            if br is not None:                        # walling only, lift unchanged
                for st in sts:
                    st["build"] = float(br) * vol0
            fr = sr.get("facade_dress_ph_m3")
            fine = fr is not None and T >= stages["dress_fine_min_towers"]
            if fine:   # fine rule: full replacement, facing at the override rate
                g = stages["geometry"]
                rb, rt, h = g["base_diam_m"] / 2, g["top_diam_m"] / 2, g["tower_height_m"]
                face_m2 = math.pi * (rb + rt) * math.sqrt((rb - rt) ** 2 + h ** 2)
                facing_m3_t = face_m2 * stages["facing_thickness_m"]
                # the Webster part stays at 8 h in this formula (spec: "1300 x 8")
                for st in sts:
                    st["dress"] = (stages["webster_md_per_tower_dress"] * 8.0
                                   + facing_m3_t * float(fr)) * hard
            wh = sr.get("webster_dress_hours")
            # addendum 8 B: the wh day replaces the 8 h Webster day INSIDE the
            # site's dress base - the site loses 1300 x (8 - wh) x TWR_N x hard,
            # facing extras stay whole (fine-rule sites keep their facing term,
            # facade overrides keep the override rate). The none rule stands:
            # sites at or below dress_none_max_towers have no dress base, so
            # nothing shrinks and no dress task is created for them.
            if wh is not None and T > stages["dress_none_max_towers"]:
                for st in sts:
                    st["dress"] -= stages["webster_md_per_tower_dress"] \
                        * (8.0 - float(wh)) * hard
    ms = (p.get("switch", {}) or {}).get("masons") or {}
    ms_exempt = set(ms.get("exempt_types") or [])
    ms_need = ms.get("need", "tholos")
    ms_vault_share = float(ms.get("vault_share", 0.5))
    ms_needs = bool(ms) and (
        (T >= 2) if ms_need == "complex"
        else (c._type not in ms_exempt))
    c._mason_needs = ms_needs
    c._mason_region = _mason_regions(str(ms.get("regions") or "")) \
        .get(ctx.uids[c.idx], 0)

    sw0 = p.get("switch", {}) or {}
    land_cuts = getattr(c, "_land_cuts", None)
    for t in range(T):
        m = c.tasks
        ti0 = len(m)
        if tech_rules:
            st = sts[t]
            if land_cuts is not None and land_cuts[t]:
                st["quarry"] += int(land_cuts[t]) * p["stages"]["split_cost_mh"]
            # F8: rule MH prices at tower start as raw x min(skill, learning^t) +
            # the tower's flat adds; transport-family tasks price at first work
            qk = Task("quarry", t, -1.0)
            qk.raw_rule, qk.flat_mh = st["quarry"], flat[t].get("quarry", 0.0)
            m.append(qk)
            if st["dress"] > 0 or flat[t].get("dress", 0.0) > 0:
                # the flat vault delta carries a dress task even on none-rule sites
                dk = Task("dress", t, -1.0)
                dk.raw_rule, dk.flat_mh = st["dress"], flat[t].get("dress", 0.0)
                m.append(dk)
            blocks = np.where(c.tower_of == t)[0]
            m.append(Task("transport", t, -1.0, block_slice=(int(blocks[0]), int(blocks[-1]) + 1)))
            if (p.get("switch", {}) or {}).get("fill"):
                # 14.7: rubble carry per tower, after the haul, owner-only
                rubble_t = float(p["switch"]["fill"]["f"]) * c.tonnes / T
                carry = Task("transport", t, -1.0)
                carry.fill_carry = True
                carry.solo = True
                carry.mh_key = "fillcarry"
                carry.aux = rubble_t
                m.append(carry)
            if (p.get("switch", {}) or {}).get("lintel"):
                # 14.10: one lintel per real tower, after the haul
                lt = Task("transport", t, -1.0)
                lt.lintel = True
                lt.solo = True
                lt.mh_key = "lintel"
                m.append(lt)
            bk = Task("build", t, -1.0)
            bk.raw_rule, bk.flat_mh = st["build"], flat[t].get("build", 0.0)
            if ms_needs:
                bk.raw_rule *= 1.0 - ms_vault_share   # the plain part
            m.append(bk)
            if ms_needs:
                # 15.2: the tower's build splits - the plain part runs normally,
                # the vault part queues for a master (mh_key masons, no skill
                # credit, help may be asked)
                vk = Task("build", t, -1.0)
                vk.raw_rule = st["build"] * ms_vault_share
                vk.flat_mh = flat[t].get("build", 0.0)
                vk.mh_key = "masons"
                vk.needs_master = True
                vk.solo = False
                m.append(vk)
            if st["lift"] > 0:
                lt = Task("lift", t, -1.0)
                # SP-22 (addendum k, OP245; supersedes A1 addendum 6 / F32):
                # lift prices UNDISCOUNTED under every lift rule - no learning,
                # no skill - so the stored tower-start factor reads 1.0.
                # Pieces still finalize at first work; the credit rule is
                # unchanged (a tower counts once, _skill_credit_stage).
                lt.price_disc = _disc(c, "lift", t)
                m.append(lt)
        else:
            # tower-formula base (tech_rules none, SC:97-99): the Webster closed
            # form prices the stages at the SKILL CURVE ONLY - no (1-rate)^t
            # learning even when learning_on; the owner's factor prices at tower
            # start, handover re-prices at the helper's skill (SC:182), lift
            # reads build's factor (F32), setup stays undiscounted. A0_verify
            # (b = 1) collapses to the closed form by itself (SC:216).
            # R4: the base splits 2,800/2,800 into build and lift by the share
            dh = p["stages"]["webster_day_hours"]
            vf = c._type_cost[0] if c._type_cost else 1.0   # 10.2 x volume
            q = Task("quarry", t, -1.0)
            q.raw_rule = p["stages"]["webster_md_per_tower_quarry"] * dh["quarry"] * vf
            q.skill_only = True
            m.append(q)
            d = Task("dress", t, -1.0)
            d.raw_rule = p["stages"]["webster_md_per_tower_dress"] * dh["dress"] * vf
            d.skill_only = True
            m.append(d)
            blocks = np.where(c.tower_of == t)[0]
            m.append(Task("transport", t, -1.0, block_slice=(int(blocks[0]), int(blocks[-1]) + 1)))
            build_full = p["stages"]["webster_md_per_tower_build"] * dh["build"] * vf
            bk = Task("build", t, -1.0)
            bk.raw_rule = build_full * (1 - p["stages"]["lift_share_of_build"])
            bk.skill_only = True
            m.append(bk)
            lt = Task("lift", t, -1.0)
            lt.raw_rule = build_full * p["stages"]["lift_share_of_build"]
            lt.skill_only = True
            m.append(lt)
    # ---- 12 extra masonry (OP106-family round): wall/village units and the
    # rifascio skin, built AFTER the towers by the same task chain (face choice,
    # haul, help). Each unit is a further "tower" (tower index T, T+1, ...),
    # priced undiscounted (no within-site learning; mh fixed at build time).
    c.n_units = 0
    ex = (p.get("switch", {}) or {}).get("extra_units") or {}
    rf = (p.get("switch", {}) or {}).get("rifascio")
    units = []
    if ex.get("wall") and T >= int(ex["wall"]["min_towers"]):
        w = ex["wall"]
        per = w["perimeter_by_towers"]
        m3 = float(per[min(T, len(per)) - 1]) * float(w["height_m"]) \
            * float(w["thickness_m"]) * float(w["fill"])
        units.append(("wall", m3, float(w["height_m"])))
    if ex.get("village") and T >= int(ex["village"]["min_towers"]):
        v = ex["village"]
        huts = v["huts_by_towers"]
        m3 = float(huts[T - 1]) * math.pi * (float(v["hut_diam_m"])
                                             + float(v["wall_thick_m"])) \
            * float(v["wall_height_m"]) * float(v["wall_thick_m"]) \
            * float(v["fill"])
        units.append(("village", m3, float(v["wall_height_m"])))
    if rf and T >= int(rf["min_towers"]):
        if np.random.default_rng([seed, ctx.uid_ints[c.idx], 1306]).random() \
                < float(rf["share"]):
            m3 = float(rf["perimeter_m"]) * float(rf["height_m"]) \
                * float(rf["thickness_m"]) * float(rf["fill"])
            units.append(("rifascio", m3, float(rf["height_m"])))
    for ui, (uname, m3, h_m) in enumerate(units):
        t_idx = T + ui
        tonnes_u = m3 * 2.386
        st_u, tof_u = B.draw_blocks(p, np.random.default_rng(
            [seed, ctx.uid_ints[c.idx], 1301, ui]), 1,
            P.mass_factor(p, c._stone_class),
            vol_mult=tonnes_u * 1000.0 / (p["stone"]["tonnes_per_tower"]
                                          * 1000.0))
        # split to the party: the same fewest-equal-pieces rule. OP245 item 5
        # (SC:673): pull_kg 'also sizes block splits' - a haul profile's pull
        # sizes the split crews, not just the trip. Wet rows keep the DRY pull
        # (SC:686 'splits use the dry pull'; mode:all is silent and follows
        # the same rule, ASSUMPTION recorded in the design note)
        rails_u = c._rule_rails
        hp_u = (p.get("switch", {}) or {}).get("haul_profile") or {}
        prof_u = hp_u.get("long" if rails_u else "short") or {}
        pull_u = float(prof_u["pull_kg"]) if "pull_kg" in prof_u \
            else (p["transport"]["f_person_kgf"]
                  / (p["transport"]["mu_long"] if rails_u
                     else p["transport"]["mu_short"]))
        crews_u = np.ceil(st_u / pull_u)
        over_u = crews_u > c.builders
        pieces_u = len(st_u)
        if over_u.any():
            n_pu = np.maximum(1, np.ceil(crews_u / max(c.builders, 1)).astype(int))
            rep_u = np.where(over_u, n_pu, 1)
            st_u = np.repeat(st_u / np.where(over_u, n_pu, 1), rep_u)
            tof_u = np.zeros(len(st_u), dtype=np.int64)
            pieces_u = len(st_u)
        base = len(c.masses)
        c.masses = np.concatenate([c.masses, st_u])
        c.tower_of = np.concatenate([c.tower_of, np.full(len(st_u), t_idx,
                                                         dtype=c.tower_of.dtype)])
        c.pieces_of[t_idx] = pieces_u
        c.tonnes_of[t_idx] = tonnes_u   # OP271-7: the unit hauls its own tonnes
        stg_u = p["stages"]
        # OP245 item 9: the units follow the same joints rule as the towers -
        # a stage_rates.joints_low override (L2 rows: every site) or the
        # site's own outcrop status picks the bedrock rate
        qj_u = sr.get("quarry_ph_m3") if isinstance(
            sr.get("quarry_ph_m3"), dict) else {}
        u_joints = ((qj_u or {}).get("joints_low") is not None
                    or bool(sw.get("l2_bedrock_all")) or c._on_outcrop)
        q_rate_u = stg_u["quarry_ph_m3_joints_low"] if u_joints \
            else stg_u["quarry_ph_m3_scree"]
        m_quarry = q_rate_u * m3 * P.hardness(p, c._stone_class)
        m_build = 700.0 * 8.0 * tonnes_u / 1350.0 * 0.5
        n_c = max(1, math.ceil(h_m / 0.9))
        m_lift = pieces_u * 0.37 * (n_c - 1) / 2.0
        # OP245 item 8 (SC:458/470 + add.7b): a unit is a tower in the chain.
        # SC:470 excludes only the WITHIN-SITE learning factor, so quarry and
        # build price on the skill curve (skill_only, SC:99 path) while the
        # unit's own completions credit the same chain (_award_stage_credit
        # already treats unit stages as tower stages); lift stays undiscounted
        # (SP-22). Was: fixed MH, never discounted.
        for stage, mh_v in (("quarry", m_quarry), ("build", m_build),
                            ("lift", m_lift)):
            if stage == "lift":
                m.append(Task(stage, t_idx, mh_v))
            else:
                tk = Task(stage, t_idx, -1.0)
                tk.raw_rule = mh_v
                tk.skill_only = True
                m.append(tk)
        m.append(Task("transport", t_idx, -1.0,
                      block_slice=(base, len(c.masses))))
    c.n_units = len(units)

    # face prior for the Q table (first-tower rule, section 4.1)
    tr = p["transport"]
    dh = p["stages"]["webster_day_hours"]
    stage_unit = (p["stages"]["webster_md_per_tower_quarry"] * dh["quarry"]
                  + p["stages"]["webster_md_per_tower_dress"] * dh["dress"]
                  + p["stages"]["webster_md_per_tower_build"] * dh["build"])
    tonnes_t = p["stone"]["tonnes_per_tower"]   # F9: prior per TONNE, like the reward
    crews = np.ceil(c.masses / tr["pull_kg_per_person"]) if c.masses is not None else None
    stage_sum = stage_unit * T
    if c._type_cost:
        stage_sum *= c._type_cost[0]          # 10.2 prior sees the scaled stages
    prior = np.zeros(len(c.faces))
    l3 = bool((p.get("switch", {}) or {}).get("l3_load_per_tonne"))
    hp = (p.get("switch", {}) or {}).get("haul_profile") or {}
    load_mh = _load_mh(tonnes_t * T, p) if l3 else 0.0   # L3 (OP106-gated)
    # C1 (addendum 5): the prior prices each face the way the run CHARGES it -
    # the site's own haul rule for land faces; sea faces as charged (land
    # legs f/0.38, boat legs 100 kg). OP245 item 4: the charged land cost is
    # SC 16.1's - the row's profile (pull_kg, moves c03 route costs,
    # speed_ms) and its load handling, not the headline constants (the old
    # prior priced every land face at C01/C38 with f/mu crews, so profile
    # rows kept far faces the charged model would have dropped)
    crews_dry = np.ceil(c.masses / (tr["f_person_kgf"] / tr["mu_short"])) \
        if c.masses is not None else None
    crews_rails = np.ceil(c.masses / (tr["f_person_kgf"] / tr["mu_long"])) \
        if c.masses is not None else None
    crews_boat = crews   # pull_kg_per_person (unchanged default)
    base_path = not p["stages"].get("tech_rules", True)
    for k, f in enumerate(c.faces):
        if f.sea:
            if base_path:
                trip = f.trip_h if (f.trip_h and np.isfinite(f.trip_h)) \
                    else 0.0
                route_mh = float((crews_boat * trip).sum()) \
                    if crews_boat is not None else 0.0
                prior[k] = -(route_mh + stage_sum + co["setup_mh"]) \
                    / (tonnes_t * T)
                continue
            land_legs = float(ctx.sea_land_t[c.idx])
            land_legs = float(ctx.sea_land_t[c.idx])
            boat = float(ctx.sea_boat_t[c.idx])
            route_mh = 0.0
            if crews_dry is not None and crews_boat is not None:
                route_mh = float((crews_dry * land_legs).sum()) \
                    + float((crews_boat * boat).sum())
        elif base_path:
            trip = (max(f.C30, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
                    + max(f.L, tr["min_haul_flatm"])
                    / tr["return_walk_ms"] / 3600.0
                    + tr["load_unload_h"])
            route_mh = float((crews_boat * trip).sum()) \
                if crews_boat is not None else 0.0
            prior[k] = -(route_mh + stage_sum + co["setup_mh"]) / (tonnes_t * T)
            continue
        else:
            # OP271-6 (add.5 C1): price the land face with the SAME function
            # the run charges - tower_transport itself on a whole-site scratch
            # task - so the prior sees the wet blend, walked pieces, carts and
            # carry exactly when the run books them, not only the profile's
            # pull/c03/speed/load terms (the old hand-rolled branch). The
            # shared loading subtraction below keeps a uniform loading
            # baseline across faces; the charged terms here are the ones that
            # move face ranking.
            saved_act = getattr(c, "act", None)
            c.act = {"face": k, "relay": 0}
            route_mh = 0.0
            if c.masses is not None and len(c.masses):
                scratch = Task("transport", 0, -1.0,
                               block_slice=(0, len(c.masses)))
                route_mh = float(tower_transport(ctx, c, scratch, {}))
            if saved_act is not None:
                c.act = saved_act
        prior[k] = -(route_mh + stage_sum + co["setup_mh"]) / (tonnes_t * T)
    if not l3:
        # profile rows charge loading as tonnes x rate once per tower
        # (face-independent); the prior subtracts it per tonne the same way
        prof_site = hp.get("long" if c._rule_rails else "short") or {}
        if "load_ph_per_t" in prof_site:
            load_mh += tonnes_t * T * float(prof_site["load_ph_per_t"])
    prior -= load_mh / (tonnes_t * T)   # the loading term, per tonne
    c.q_face = prior.copy()
    c.q_face = prior.copy()
    c.q_relay = np.zeros(4)
    c.q_track = np.zeros(2)
    for dim in ("req_quarry", "req_dress", "req_build"):
        c.q_req[dim] = np.zeros(2)
    for k, t in enumerate(c.tasks):           # 10 unit cohorts: tower -> first task index
        c.task_start.setdefault(t.tower, k)


def ramp_earth_cost(p: dict) -> float:
    """14.3: earth cost per m3 = (dig 4.2 + rho/1000 + rho x 0.000444) x 2."""
    rho = p.get("ramp", {}).get("earth_density_kg_m3", 1600)
    return (4.2 + rho / 1000.0 + rho * 0.000444) * 2.0


def ramp_lift_mh(p: dict, h_m: float | None = None) -> float:
    """14.4 ramp (h_m None): one straight ramp to H = 14 m, V = 0.5 x (H/0.2) x H x 3.0.
    With h_m: the 14.3 rule (kind-dependent volume, switch.lift_ramp)."""
    if h_m is None:
        h, s, w = p["stages"]["geometry"]["tower_height_m"], 0.2, 3.0
        vol = 0.5 * (h / s) * h * w
    else:
        lr = p.get("switch", {}).get("lift_ramp", {})
        s = float(lr.get("slope", 0.2))
        if lr.get("kind", "straight") == "spiral":
            w0 = float(lr.get("width0_m", 3.0))
            w1 = float(lr.get("width1_m", 1.5))
            length = h_m / s
            vol = s * length * length * (w0 / 2.0 + (w1 - w0) / 3.0)
        else:
            w = float(lr.get("width_m", 3.0))
            vol = 0.5 * (h_m / s) * h_m * w
    return vol * ramp_earth_cost(p)


def tower_stage_hours(c: Community, t: int) -> dict:
    """Headline-rule per-tower hours (tech_rules on), via model.blocks rules.
    F8: RAW hours, undiscounted. Learning and skill apply once at task pricing
    (min(skill, learning^t), PM:172); the D-038 flat adds book separately."""
    p = c.p
    st, stages = p["stone"], p["stages"]
    vol = st["tonnes_per_tower"] * 1000.0 / st["webster_density_kg_m3"]
    hard = P.hardness(p, c._stone_class)
    on_out = bool(c._on_outcrop)
    if (p.get("switch", {}) or {}).get("l2_bedrock_all"):
        # L2 (addendum 4, OP106-gated): no loose stone - bedrock joints rate
        # everywhere; on-outcrop still sets the haul floor and the stone set
        q_rate = stages["quarry_ph_m3_joints_low"]
    else:
        q_rate = stages["quarry_ph_m3_joints_low"] if on_out \
            else stages["quarry_ph_m3_scree"]
    quarry = q_rate * vol * hard
    if c.towers >= stages["dress_fine_min_towers"]:
        dress_t = (stages["webster_md_per_tower_dress"] * stages["webster_day_hours"]["dress"]
                   + p["derived"]["facade_extra_ph_per_tower"])
    elif c.towers > stages["dress_none_max_towers"]:
        dress_t = stages["webster_md_per_tower_dress"] * stages["webster_day_hours"]["dress"]
    else:
        dress_t = 0.0
    dress = dress_t * hard
    build = (stages["webster_md_per_tower_build"] * stages["webster_day_hours"]["build"]
             * (1 - stages["lift_share_of_build"]))
    blocks = np.where(c.tower_of == t)[0]
    is_proto = c._type.startswith("Nuraghe a corridoio")
    override = p["stages"].get("lift_override")
    if p.get("switch", {}).get("lift_ramp") and not is_proto:
        # 14.3: ramp replaces the stair lift; courses at or above h stay stair-lifted
        lr = p["switch"]["lift_ramp"]
        h_r = float(lr.get("h_m", 7.5))
        g = p["stages"]["geometry"]
        n_courses = p["derived"]["n_courses"]
        shares = P._cone_course_shares(g["base_diam_m"] / 2, g["top_diam_m"] / 2,
                                       g["tower_height_m"], n_courses)
        course_h = g["tower_height_m"] / n_courses
        k_above = int(np.ceil(h_r / course_h)) if course_h > 0 else 0
        frac_above = float(shares[k_above:].sum()) if k_above < n_courses else 0.0
        lift = ramp_lift_mh(p, h_m=h_r) * c.towers + len(blocks) * frac_above * \
            p["stages"]["lever_ph_per_block_course"] * (1.0 / 0.9)
    elif override == "stair":
        lift = len(blocks) * p["derived"]["lift_ph_per_piece_stair"]
    elif override == "lever":
        lift = len(blocks) * p["derived"]["lift_ph_per_piece_lever"]
    elif override == "ramp":
        lift = ramp_lift_mh(p)
    else:
        per_piece = (p["derived"]["lift_ph_per_piece_lever"] if is_proto
                     else p["derived"]["lift_ph_per_piece_stair"])
        lift = len(blocks) * per_piece
    out = {"quarry": quarry, "dress": dress, "build": build, "lift": lift}
    tc = getattr(c, "_type_cost", None)      # 10.2: quarry/dress/build x volume, lift x height
    if tc:
        out["quarry"] *= tc[0]
        out["dress"] *= tc[0]
        out["build"] *= tc[0]
        out["lift"] *= tc[1]
    sb = _mudbrick_sb(p)                     # 14.9: quarry/dress shrink by the brick top
    if sb is not None:
        out["quarry"] *= 1.0 - sb
        out["dress"] *= 1.0 - sb
    return out


@lru_cache(maxsize=None)
def _mason_regions(mode: str) -> dict:
    """15.2 regional master-mason pools: uid -> region. Cached module-level so
    late-spawning cohorts (phased starts) carry their real region too: before
    R022 layer 2 only the comms alive at pool build had the attribute, and a
    later-spawning queued site crashed the assignment scan on it."""
    if mode == "tribes":
        _t = pd.read_csv(ROOT.parent / "data/inputs/extra"
                         / "network_groups_G133_tribe.csv")
        return {r["UID"]: int(r["group"]) for _, r in _t.iterrows()}
    if mode == "regions8":
        _t = pd.read_csv(ROOT.parent / "data/inputs/extra"
                         / "mason_regions8.csv")
        return {r["UID"]: int(r["region"]) for _, r in _t.iterrows()}
    return {}


def setup_community(ctx: Context, seed: int, i: int) -> Community:
    p = ctx.p
    rng_site = np.random.default_rng([seed, ctx.uid_ints[i]])
    tech_rules = p["stages"].get("tech_rules", True)
    is_proto = ctx.types[i].startswith("Nuraghe a corridoio")
    if tech_rules:
        residents = B.residents_draw(p, rng_site, int(ctx.towers[i]))
        builders = B.builders(p, residents)
        fixed_b = p["work_party"].get("builders_rule") == "fixed"
        if fixed_b:
            builders = int(p["work_party"].get("builders_fixed", builders))
        mf = P.mass_factor(p, ctx.stone_classes[i])
    else:
        u = float(rng_site.uniform(0.9, 1.1))     # first draw of the site stream (3.2)
        builders = int(min(200, max(50, round(round(50 + 25 * (ctx.towers[i] - 1)) * u))))
        mf = 1.0
    builders_drawn = builders
    # 11.1 / SC:430: B = max(1, min(B_drawn, cap)) applies BEFORE the block
    # split and before the Community is built, so splits and pieces move with
    # the capped party (OP179 finding 2). B0 keeps the drawn party.
    if ctx.food_sw and ctx.food_sw[0] == "food_cap":     # 11.1 food-limited crews
        ha = ctx.food_ha.get(ctx.uids[i])
        if ha is not None:
            cap = food_cap_of(ha, ctx.food_sw[1], int(p["time"]["season_days"]))
            c_food_cap = cap
            builders = max(1, min(builders, cap))
    else:
        c_food_cap = None
    tcf = _type_cost_fac(p, ctx.types[i])     # 10.2 (volume, height) mults or None
    sd = (p.get("switch", {}) or {}).get("size_draw")
    if sd and int(ctx.towers[i]) == 1:
        # 14.13: single towers draw a size class, applied as in 10.2
        shares = np.asarray(sd["floor_shares"], dtype=float)
        k = int(np.random.default_rng([seed, ctx.uid_ints[i], 2501]).choice(
            3, p=shares / shares.sum()))
        fac = (float(sd["volume"][k]), float(sd["height"][k]))
        tcf = fac if tcf is None else (tcf[0] * fac[0], tcf[1] * fac[1])
    sb = _mudbrick_sb(p)                      # 14.9 stone share (None when off)
    fl_p = (p.get("switch", {}) or {}).get("fill")   # 14.7: block target x (1 - f)
    f_fac = (1.0 - float(fl_p["f"])) if fl_p else 1.0
    masses, tower_of = B.draw_blocks(p, rng_site, int(ctx.towers[i]), mf,
                                     vol_mult=((tcf[0] if tcf else 1.0)
                                               * (1.0 - sb if sb is not None else 1.0)
                                               * f_fac))
    c = Community(idx=i, towers=int(ctx.towers[i]), builders=builders,
                  faces=ctx.faces_of(i, sea_on=(p["sea"].get("sea_kn") is not None)),
                  masses=masses, tower_of=tower_of, p=p)
    # Gate fix (5 Nov) as corrected by A3 (addendum 3): the rails/dry rule and
    # the near-site rule read the site's OWN dry-ground (mu 0.38) route length
    # to its cheapest face - the mu-0.38-optimal route (haul_len38), which can
    # differ from both face 0's mu-0.3 length and the mu-0.3 winner route.
    c._L_own = float(ctx.L38[i])
    c._rule_rails = False   # base path has no rails choice (C1: prices coincide)
    c.mh = {k: 0.0 for k in ("total", "own", "received", "given", "walk", "setup",
                             "track", "quarry", "dress", "transport", "build", "lift",
                             "repair", "found", "fillcarry", "lintel")}
    # OP072-F7: headline land splitting (yaml split_cost_mh: "split into the FEWEST
    # EQUAL PIECES that fit"): a block whose crew exceeds the work party is cut once
    # into ceil(crew/B) equal pieces, costing ceil(crew/B) - 1 x split_cost_mh, booked
    # to its tower's quarry; the pieces feed the lift (OP064-10) and match
    # blocks.stage_hours exactly. Sea faces re-split at runtime against the payload.
    # Deterministic: no rng. Pieces stay in draw order (np.repeat expands in place).
    row = ctx.frame.iloc[i]
    c._C38 = float(row["C38"]) if "C38" in ctx.frame and np.isfinite(row.get("C38", np.nan)) \
        else float(row.get("haul_flatm", 100.0))
    c._C01 = float(row["C01"]) if "C01" in ctx.frame and np.isfinite(row.get("C01", np.nan)) \
        else np.nan
    th = ctx.trip_h[i]
    c._trip_h = float(th) if np.isfinite(th) else None

    land_cuts = np.zeros(int(ctx.towers[i]), dtype=int)
    c._food_cap = c_food_cap
    if tech_rules and len(c.faces):
        # L1 (addendum 4, OP106-gated): rails are a CHOICE with a laying cost,
        # not a distance threshold; default OFF = the long_min_haul_m threshold
        tr1 = p["transport"]
        c._rule_rails = c._L_own > tr1["long_min_haul_m"]   # default (gate rule)
        if (p.get("switch", {}) or {}).get("l1_rail_choice"):
            # L1: the cheaper of the dry and the rails totals on the site's own
            # winner route; the rails choice books the laying once, shared over
            # the towers, to transport
            m_dry = np.ceil(masses / (tr1["f_person_kgf"] / tr1["mu_short"]))
            m_rails = np.ceil(masses / (tr1["f_person_kgf"] / tr1["mu_long"]))
            trip_dry = (_trip(p, c._C38, c._L_own, load_full=False)
                        + _load_mh(c.tonnes / c.towers, p))
            trip_rails = (_trip(p, c._C01, c._L_own, load_full=False)
                          + _load_mh(c.tonnes / c.towers, p))
            lay = float(tr1["rail_lay_mh_per_m"]) * c._L_own
            dry_total = float((m_dry * trip_dry).sum())
            rails_total = float((m_rails * trip_rails).sum()) + lay
            if rails_total < dry_total:
                c._rule_rails = True
                c.mh["own"] = c.mh.get("own", 0.0) + lay      # the laying is the
                c.mh["transport"] = c.mh.get("transport", 0.0) + lay   # site's work
            else:
                c._rule_rails = False
        # OP245 item 5 (SC:673): pull_kg also sizes block splits - the
        # profile's pull replaces the headline f/mu crews here, the same pull
        # the charged trip then uses (wet rows keep the dry pull, SC:686)
        hp_l = (p.get("switch", {}) or {}).get("haul_profile") or {}
        prof_l = hp_l.get("long" if c._rule_rails else "short") or {}
        pull_l = float(prof_l["pull_kg"]) if "pull_kg" in prof_l \
            else (p["transport"]["f_person_kgf"]
                  / (p["transport"]["mu_long"] if c._rule_rails
                     else p["transport"]["mu_short"]))
        crews = np.ceil(masses / pull_l)
        over = crews > builders
        if over.any():
            n_pieces = np.maximum(1, np.ceil(crews / max(builders, 1)).astype(int))
            splits = np.where(over, n_pieces - 1, 0)
            for t in np.unique(tower_of[over]):
                land_cuts[t] = int(splits[tower_of == t].sum())
            rep = np.where(over, n_pieces, 1)
            masses = np.repeat(masses / np.where(over, n_pieces, 1), rep)
            tower_of = np.repeat(tower_of, rep)
        c._land_cuts = land_cuts
        c.masses = masses          # the Community was built with the unsplit arrays
        c.tower_of = tower_of
    for _t in range(int(ctx.towers[i])):       # R7: pieces per tower (land blocks
        c.pieces_of[_t] = int((tower_of == _t).sum())   # pre-split when off)
    c._type_cost = tcf                        # 10.2 type cost, None when off
    c.B0 = builders_drawn                     # drawn party, pre-cap (11.1 test contract)
    c.residents = residents if tech_rules else None
    c.builders_fixed = bool(fixed_b) if tech_rules else True
    c.tonnes = p["stone"]["tonnes_per_tower"] * c.towers * mf
    if tcf:
        c.tonnes *= tcf[0]
    if sb is not None:
        c.tonnes *= 1.0 - sb                  # 14.9 the stone actually quarried
    for _t in range(int(c.towers)):           # OP271-7: the loading base reads
        c.tonnes_of[_t] = c.tonnes / c.towers  # the task's own tonnes
    if ctx.food_sw and ctx.food_sw[0] == "food_cap":
        pass   # SC:430: the cap clamped builders before the split (see above)
    elif ctx.food_sw and ctx.food_sw[0] == "feast_attract":   # 11.2 feast surplus
        ha = ctx.food_ha.get(ctx.uids[i])
        if ha is not None:
            c._surplus_t = float(ctx.food_sw[1]["surplus_share"]) * \
                food_production(ha, ctx.food_sw[1]) / 1000.0
    c._stone_class = ctx.stone_classes[i]
    c._on_outcrop = bool(ctx.on_outcrop[i])
    c._type = ctx.types[i]
    lv = (p.get("switch", {}) or {}).get("levy")   # 15.1: seats keep a levy list
    if lv and c.towers >= 2:
        R_l = float(lv["R_m"])
        nbrs = ctx.tree.query_ball_point(ctx.coords[i], R_l)
        c._levy_list = sorted(
            (j for j in nbrs if int(ctx.towers[j]) < 2),
            key=lambda j: (float(np.hypot(*(ctx.coords[i] - ctx.coords[j]))), j))
    else:
        c._levy_list = None
    build_tasks(c, ctx, seed, tech_rules)
    return c


# ---------------------------------------------------------------- transport MH
def _trip(p, C, L, load_full=True):
    """The tower-formula base trip (verify path, frozen A0 formula). L3 loading
    books per tonne on the tech path, not here."""
    tr = p["transport"]
    return (max(C, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
            + max(L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
            + (tr["load_unload_h"] if load_full else tr["load_unload_h"] / 2.0))


def tower_transport(ctx: "Context", c: Community, task: Task, tracked,
                    jc: "Community | None" = None) -> float:
    """Transport MH of the tower's blocks on the chosen face with the chosen relay,
    under the current tracked-cell state.

    tech_rules on (headline): per-face dry/rails rule — rails when the face's route
    L > 1,000 m (C = C01, crews at f/mu_long), else dry (C = C38, crews at f/mu_short);
    the reference sea trip is verbatim on the sea face (D-026). Falls back to the
    winner-frame scalars when the k-best table lacks the site.
    tech_rules=none (tower-formula base): mu 0.3 pricing on the face's C30/L, crews at
    transport.pull_kg_per_person, optional relay split; tracked cells (own or allies')
    price per 4.3 when the track dimension chose 1."""
    p = c.p
    tr = p["transport"]
    si, ei = task.block_slice
    masses = c.masses[si:ei]
    f = c.faces[c.act["face"]]
    tech = p["stages"].get("tech_rules", True)
    if f.sea:
        # 6: split so no piece exceeds payload and no crew exceeds the work party;
        # every cut adds a piece and costs split_cost_mh; crews price per final piece
        payload = p["sea"]["payload_kg"]
        ks = np.ceil(masses / payload).astype(int)
        pieces = np.repeat(masses / ks, ks)   # OP070: one call, not one np.full/block
        n_cuts = int(ks.sum() - len(masses))         # payload cuts
        pull_land = tr["f_person_kgf"] / tr["mu_short"]
        pull_boat = tr["pull_kg_per_person"]
        for _ in range(8):
            crew = np.ceil(pieces / pull_land)
            over = crew > c.builders
            if not over.any():
                break
            n_cuts += int(over.sum())
            pieces = np.concatenate([pieces[~over], np.repeat(pieces[over] / 2.0, 2)])
        crew_land = np.ceil(pieces / pull_land)
        crew_boat = np.ceil(pieces / pull_boat)
        hoist_ph = float(p["sea"].get("hoist_ph", 0.0))   # F29: FREE default, no row carries hoist
        c.tower_pieces[task.tower] = pieces          # OP064-10: the lift counts pieces
        c.tower_cuts[task.tower] = n_cuts
        mh = float((crew_land * f.land_t + crew_boat * f.boat_t).sum())
        mh += len(pieces) * f.hoist_m * hoist_ph
        return mh + n_cuts * p["stages"]["split_cost_mh"]
    if tech:
        rails = getattr(c, "_rule_rails", None)
        if rails is None:
            rails = c.faces[0].L > tr["long_min_haul_m"]
            c._rule_rails = rails
        rule = "long" if rails else "short"
        hp = (p.get("switch", {}) or {}).get("haul_profile") or {}
        wet = hp.get("wet")
        if wet and (rule != "short" or rails):
            wet = None            # wetted sand: dry-ground routes only
        prof = hp.get(rule) or {}
        f_wet = 0.0               # the wetted share of the route (16.1)
        wet_moves = None
        if wet:
            import rasterio
            moves_key = str(wet.get("moves", "c019"))
            raster_map = {"c019": "sardinia_drag_cost_8dir_mu019_25832_int.tif",
                          "c0228": "sardinia_drag_cost_8dir_mu0228_25832_int.tif",
                          "c0281": "sardinia_drag_cost_8dir_mu02812_25832_int.tif"}
            key = str(wet.get("key", "wet500"))
            bit = 2 if key == "sandwet500" else 1
            if getattr(ctx, "_wet_cache", None) is None:
                ctx._wet_cache = {}
            if moves_key not in ctx._wet_cache:
                with rasterio.open((ROOT.parent / "data/inputs/extra"
                                    / raster_map[moves_key]).resolve()) as r:
                    ctx._wet_cache[moves_key] = np.asarray(r.read(), dtype=np.float64)
                with rasterio.open((ROOT.parent / "data/inputs/extra"
                                    / "sardinia_wetground_classes_25832.tif").resolve()) as r:
                    ctx._wet_cache["classes"] = np.asarray(r.read()[0])
            wet_arr = ctx._wet_cache[moves_key]
            cls_arr = ctx._wet_cache["classes"]
            # f: length-weighted share of face 0's route cells in the key class
            if wet.get("mode") == "all":
                f_wet = 1.0
            else:
                if getattr(ctx, "paths", None) is not None \
                        and f"offs::{ctx.uids[c.idx]}" in ctx.paths:
                    _o = ctx.paths[f"offs::{ctx.uids[c.idx]}"]
                    _cells = ctx.paths[f"paths::{ctx.uids[c.idx]}"][_o[0]:_o[1]]
                    _r, _cc = _cells // GRID_W, _cells % GRID_W
                    f_wet = float(np.mean((cls_arr[_r, _cc] & bit) > 0)) \
                        if len(_cells) else 0.0
                else:
                    try:
                        import csv as _csv
                        with open((ROOT.parent / "data/inputs/extra"
                                   / "site_wetground.csv").resolve()) as _fh:
                            for _row in _csv.DictReader(_fh):
                                if _row.get("UID") == ctx.uids[c.idx]:
                                    f_wet = 1.0 if int(_row.get(key, 0)) else 0.0
                                    break
                    except OSError:
                        f_wet = 0.0
            # wet move costs along the CHOSEN face's route (same cell sequence)
            if getattr(ctx, "paths", None) is not None and f.k >= 0 \
                    and f"offs::{ctx.uids[c.idx]}" in ctx.paths:
                _o = ctx.paths[f"offs::{ctx.uids[c.idx]}"]
                _cells = ctx.paths[f"paths::{ctx.uids[c.idx]}"][_o[f.k]:_o[f.k + 1]]
                _r, _cc = _cells // GRID_W, _cells % GRID_W
                dr = np.diff(_r)
                dc = np.diff(_cc)
                band = {(-1, 0): 0, (-1, 1): 1, (0, 1): 2, (1, 1): 3,
                        (1, 0): 4, (1, -1): 5, (0, -1): 6, (-1, -1): 7}
                bidx = np.array([band.get((int(a), int(b)), 0)
                                 for a, b in zip(dr, dc)]) if len(dr) else \
                    np.zeros(0, dtype=int)
                lens = np.where((dr + dc) == 2, 30.0 * np.sqrt(2.0), 30.0) \
                    if len(_cells) > 1 else np.zeros(0)
                wet_moves = (wet_arr[bidx, _r[:-1], _cc[:-1]]
                             if len(bidx) else np.zeros(0))
        else:
            prof = hp.get(rule) or {}
        mu = tr["mu_long"] if rails else tr["mu_short"]
        pull = float(prof["pull_kg"]) if "pull_kg" in prof else tr["f_person_kgf"] / mu
        C = f.C01 if rails else f.C38
        if not np.isfinite(C):          # winner-only fallback scalars
            C = (c._C01 if rails else c._C38)
        if prof.get("moves") == "c03" and getattr(ctx, "paths", None) is not None \
                and f.k >= 0:
            # 16.1: route priced on the mu-0.3 per-move costs of the SAME route
            uid = ctx.uids[c.idx]
            offs = ctx.paths[f"offs::{uid}"]
            n_cells = int(offs[f.k + 1] - offs[f.k])
            mstart = int(offs[f.k]) - f.k          # moves before this face
            C = float(ctx.paths[f"moves03::{uid}"][mstart:mstart + n_cells - 1].sum())
            task._face_c03 = C                     # F15: leg 1 splits the same cost
        cy = (p.get("switch", {}) or {}).get("carry")
        if cy and f.L <= float(cy["max_m"]):
            # 16.2: a whole trip within max_m costs tower tonnes x ph_per_t
            # (Erasmus 1965 via Webster 1991); relay legs are excluded (the
            # 300 flat-m relay gate already excludes these short routes)
            return c.tonnes / c.towers * float(cy["ph_per_t"])
        ca = (p.get("switch", {}) or {}).get("carts")
        if ca and rails and c.towers >= int(ca["min_towers"]):
            # 14.12: ox carts replace the rails haul on land (ox time is not labour)
            tonnes_t = c.tonnes / c.towers
            L_c = max(f.L, tr["min_haul_flatm"])   # addendum 3: param floor
            return (math.ceil(tonnes_t / float(ca["payload_t"]))
                    * int(ca["men_per_wagon"])
                    * (L_c / float(ca["loaded_ms"]) + L_c / float(ca["empty_ms"]))
                    / 3600.0 + tonnes_t * float(ca["load_ph_per_t"]))
        speed = float(prof.get("speed_ms") or tr["drag_speed_ms"])
        # L3 (addendum 4, OP106-gated): loading labour = load_ph_per_t x tonnes
        # once per tower (the profile's own rate overrides); default OFF = the
        # fixed per-crew load_unload_h per trip
        l3 = bool((p.get("switch", {}) or {}).get("l3_load_per_tonne"))
        # OP245 item 6 (add.8b, 06i:16-18): L3 loads the STONE tonnes moved on
        # the haul - the rubble share never loads (was: c.tonnes, which counts
        # the fill rubble back in per SC:561). OP271-7: the base is the TASK's
        # own tonnes - a unit task loads its unit tonnes (SC:466 m3 x 2.386,
        # the unit's m3 already carries its fill), a tower task the tower's
        tps = c.tonnes_of.get(task.tower)
        if tps is None:
            tps = c.tonnes / c.towers
        stone_t = tps * (1.0 - getattr(c, "_fill_f", 0.0)) \
            if task.tower < c.towers else tps
        trip = (np.maximum(C, tr["min_haul_flatm"]) / speed / 3600.0
                + np.maximum(f.L, tr["min_haul_flatm"])
                / tr["return_walk_ms"] / 3600.0
                + (0.0 if (l3 or "load_ph_per_t" in prof)
                   else tr["load_unload_h"]))
        if "load_ph_per_t" in prof:
            load_h = stone_t * float(prof["load_ph_per_t"])
            return float((np.ceil(masses / pull) * trip).sum() + load_h)
        load_h = _load_mh(stone_t, p) if l3 else 0.0
        cost = np.ceil(masses / pull) * trip
        wk = hp.get("walk")
        if wk:
            # 16.1 walked blocks: heavy pieces a walking crew can move go by foot at
            # min(sledge, walk); other pieces are sledged (per-piece rule, first)
            kgpp = float(wk["kg_per_person"])
            wtrip = (np.maximum(C, tr["min_haul_flatm"]) / float(wk["speed_ms"]) / 3600.0
                     + np.maximum(f.L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
                     + float(wk["load_h"]))
            cw = np.maximum(float(wk["min_crew"]), np.ceil(masses / kgpp))
            wok = (masses >= float(wk.get("min_kg", 0.0))) & (cw <= c.builders)
            cost = np.where(wok, np.minimum(cost, cw * wtrip), cost)
        tot = float(cost.sum())
        cl_sh = getattr(c, "_clear_shares", None)
        if cl_sh is not None:
            s_t = cl_sh.get(task.tower, 0.0)
            if s_t > 0:
                # 14.8: share s_t of the tower's haul comes from the site's own
                # vicinity at the minimum-haul trip, crews at the dry pull
                # (scalar blends act on the tower TOTAL, never per block).
                # OP245 item 2 (add.8 A, 06h:6-11): L3 loads per tonne ONCE -
                # the once-per-tonne term at the return IS that loading - and
                # the clearance trip carries NO per-crew load time (the old
                # load_full=False put load_unload_h/2 per crew inside
                # trip_min, and the extra _load_mh here loaded the tower's
                # tonnes a second time)
                pull_dry = tr["f_person_kgf"] / tr["mu_short"]
                l3c = bool((p.get("switch", {}) or {}).get("l3_load_per_tonne"))
                trip_min = _trip(p, tr["min_haul_flatm"], tr["min_haul_flatm"],
                                 load_full=True)
                if l3c:
                    trip_min -= tr["load_unload_h"]
                clear_h = float((np.ceil(masses / pull_dry) * trip_min).sum())
                tot = (1.0 - s_t) * tot + s_t * clear_h
        sh_b = getattr(c, "_bichrome_share", None)
        if sh_b:
            # 14.11: a b x phi share of the stone comes from the contrast outcrop
            tot = (1.0 - sh_b) * tot + sh_b * c._bichrome_haul[task.tower]
        if wet and f_wet > 0:
            # 16.1 wet: pull 30/mu_wet, move costs at mu_wet; the walk and the
            # loading keep their dry form; labour = (1-f) x dry + f x wet
            wet_pull = tr["f_person_kgf"] / float(wet["mu"])
            wet_crews = np.ceil(masses / wet_pull)
            wet_drag = float(np.sum(wet_moves)) / speed / 3600.0 \
                if wet_moves is not None and len(wet_moves) \
                else max(C, tr["min_haul_flatm"]) / speed / 3600.0
            wet_trip = (wet_drag
                        + np.maximum(f.L, tr["min_haul_flatm"])
                        / tr["return_walk_ms"] / 3600.0
                        + (0.0 if l3 else tr["load_unload_h"]))
            # OP179 (8 A, M3): the per-tonne loading sums to the tower's tonnes
            # ONCE over the profile weights - it books at the return, never
            # inside the wet blend
            wet_total = float((wet_crews * wet_trip).sum())
            tot = (1.0 - f_wet) * tot + f_wet * wet_total
        return tot + load_h          # L3 (OP106-gated): the tower's loading, once
    # tower-formula base
    pull = tr["pull_kg_per_person"]
    crews = np.ceil(masses / pull)
    C, L = f.C30, f.L
    # SC:190-197: tracked cells lower friction for the owner and its allies on
    # ANY route over them - the benefit does not depend on this tower's own
    # track choice (SC:194). On a relay WITH an accepting helper, leg 1 prices
    # under the tracks the HELPER can use (SC:186) and leg 2 under the
    # owner's; without a helper the route prices whole (SC:125)
    tmask = tmask_h = lens = None
    m03 = m01 = None
    if getattr(ctx, "paths", None) is not None and f.k >= 0:
        uid = ctx.uids[c.idx]
        paths = ctx.paths[f"paths::{uid}"]
        offs = ctx.paths[f"offs::{uid}"]
        n_cells_f = int(offs[f.k + 1] - offs[f.k])
        mstart = int(offs[f.k]) - f.k          # moves before this face = cells - faces
        m03 = ctx.paths[f"moves03::{uid}"][mstart:mstart + n_cells_f - 1].astype(np.float64)
        m01 = ctx.paths[f"moves01::{uid}"][mstart:mstart + n_cells_f - 1].astype(np.float64)
        cells_all = paths[offs[f.k]:offs[f.k + 1]]     # the face's full cell list
        rr, cc = cells_all // GRID_W, cells_all % GRID_W
        dr = np.abs(np.diff(rr))
        dc = np.abs(np.diff(cc))
        lens = np.where((dr + dc) == 2, 30.0 * np.sqrt(2.0), 30.0) if len(cells_all) > 1 \
            else np.zeros(0)                            # n-1 moves
        cells_q = cells_all[:-1]   # quarry-side cell of each move (ownership test)
        if len(lens) == 0 or len(m03) != len(lens):
            m03 = m01 = None                        # malformed route: untracked
        else:
            owners = np.array([tracked.get(int(u), -1) for u in cells_q])
            allied = np.array([(o == c.idx) or (o >= 0 and comms_ok(ctx, c, o))
                               for o in owners])
            tmask = allied & (owners >= 0)
            if not tmask.any():
                tmask = None                        # nothing tracked for us here
            if jc is not None:
                allied_h = np.array([(o == jc.idx) or (o >= 0 and comms_ok(ctx, jc, o))
                                     for o in owners])
                tmask_h = allied_h & (owners >= 0)
    relay = c.act["relay"]
    helper_leg = task.leg1_helper >= 0 and jc is not None
    relayed = relay > 0 and C >= p["cooperation"]["relay_min_flatm"] and helper_leg
    if tmask is None and not relayed:
        # SC:125: no accepting helper (or no relay) - the whole-route trip
        return float((crews * _trip(p, C, L)).sum())
    # E1 (addendum 6): L3 applies only to tech-rules rows; tower-formula
    # rows (tech_rules none) keep load_unload_h per crew on every trip,
    # tracked or not
    l3t = bool((p.get("switch", {}) or {}).get("l3_load_per_tonne")) \
        and p["stages"].get("tech_rules", True) is not None
    _ld = (0.0 if l3t else tr["load_unload_h"])
    crews300 = np.ceil(masses / (tr["f_person_kgf"] / p["cooperation"]["track_mu"]))

    def _leg_mh(sl, mask, l_leg, crews_r, crews300_r):
        """One leg under its own tracked cells: SC:126 trip (no floor,
        load_unload_h / 2), SC:195-197 cheaper of the two crew regimes."""
        tm = mask[sl] if mask is not None \
            else np.zeros(len(m03[sl]), dtype=bool)
        C100_l = float(np.where(tm, np.maximum(0.5 * lens[sl], m01[sl] * (0.1 / 0.3)),
                                m03[sl]).sum()) if len(m03[sl]) else 0.0
        C300_l = float(np.where(tm, m01[sl],
                                np.maximum(0.5 * lens[sl], m03[sl] * (0.3 / 0.1))).sum()) \
            if len(m03[sl]) else 0.0
        t100 = float((crews_r * (C100_l / tr["drag_speed_ms"] / 3600.0
                                 + l_leg / tr["return_walk_ms"] / 3600.0
                                 + tr["load_unload_h"] / 2.0)).sum())
        t300 = float((crews300_r * (C300_l / tr["drag_speed_ms"] / 3600.0
                                    + l_leg / tr["return_walk_ms"] / 3600.0
                                    + tr["load_unload_h"] / 2.0)).sum())
        return min(t100, t300)

    if relayed and m03 is not None:
        # SC:185/186: the legs price separately - leg 1 (the helper's haul)
        # under the helper's allied tracks, leg 2 under the owner's. Leg 1 is
        # booked to the helper; the owner's task carries leg 2 ONLY.
        k = int(np.searchsorted(np.cumsum(m03), relay * m03.sum(), side="left"))
        k = min(max(k, 1), len(m03) - 1) if len(m03) > 1 else 1
        l1, l2 = L * relay, L * (1.0 - relay)
        leg1 = _leg_mh(slice(0, k), tmask_h, l1, crews, crews300)
        leg2 = _leg_mh(slice(k, None), tmask, l2, crews, crews300)
        task.leg1_mh = leg1
        return leg2
    if relayed:
        # no per-move data: proportional legs, same SC:126 terms
        c1, l1 = C * relay, L * relay
        c2, l2 = C - c1, L - l1
        t1 = (crews * (c1 / tr["drag_speed_ms"] / 3600.0
                       + l1 / tr["return_walk_ms"] / 3600.0
                       + tr["load_unload_h"] / 2.0)).sum()
        t2 = (crews * (c2 / tr["drag_speed_ms"] / 3600.0
                       + l2 / tr["return_walk_ms"] / 3600.0
                       + tr["load_unload_h"] / 2.0)).sum()
        t300_1 = (crews300 * (c1 / tr["drag_speed_ms"] / 3600.0
                              + l1 / tr["return_walk_ms"] / 3600.0
                              + tr["load_unload_h"] / 2.0)).sum()
        t300_2 = (crews300 * (c2 / tr["drag_speed_ms"] / 3600.0
                              + l2 / tr["return_walk_ms"] / 3600.0
                              + tr["load_unload_h"] / 2.0)).sum()
        task.leg1_mh = float(min(t1, t300_1))
        return float(min(t2, t300_2))
    if tmask is None:
        return float((crews * _trip(p, C, L)).sum())
    # whole route under the owner's tracked cells (SC:125 whole trip)
    C100 = np.where(tmask, np.maximum(0.5 * lens, m01 * (0.1 / 0.3)), m03).sum()
    C300 = np.where(tmask, m01,
                    np.maximum(0.5 * lens, m03 * (0.3 / 0.1))).sum()
    trip100 = (max(C100, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
               + max(L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
               + _ld)
    trip300 = (max(C300, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
               + max(L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
               + _ld)
    # L3 (OP106-gated): the tower's loading labour, once
    return float(min((crews * trip100).sum(), (crews300 * trip300).sum())) \
        + (_load_mh(c.tonnes / c.towers, p) if l3t else 0.0)


def comms_ok(ctx, c, o):
    """tracked-cell pricing applies for the owner or its allies (4.3); alliances are
    resolved by the caller's trust state via the community attribute set at spawn."""
    return o in c.allies_now

# ---------------------------------------------------------------- cooperation
def tower_lift_mh(c: Community, task: Task) -> float:
    """Lift MH of one tower at runtime (OP064-10): pieces = blocks + the sea cuts the
    chosen face made. switch.lift_graded (14.2) replaces the whole lift."""
    p = c.p
    pieces_m = c.tower_pieces.get(task.tower)
    if pieces_m is None:                      # land face: blocks are the pieces
        blocks = np.where(c.tower_of == task.tower)[0]
        pieces_m = c.masses[blocks]
    n_pieces = len(pieces_m)
    c.pieces_of[task.tower] = n_pieces        # R7: the priced piece count
    gl = (p.get("switch", {}) or {}).get("lift_graded")
    if gl:
        # 14.2: course = min(15, searchsorted(cw, frac)) over the pieces in draw
        # order (rate) or heaviest first (order); lever x course x 0.37,
        # stair pieces at course >= 1 x 0.37 x (1/0.9), mass in ref units
        g = p["stages"]["geometry"]
        shares = P._cone_course_shares(g["base_diam_m"] / 2, g["top_diam_m"] / 2,
                                       g["tower_height_m"], 16)
        cw = np.cumsum(shares)
        m = np.sort(pieces_m)[::-1] if gl.get("mode") == "order" else np.asarray(pieces_m)
        frac = (np.cumsum(m) - m) / max(m.sum(), 1e-9)
        course = np.minimum(15, np.searchsorted(cw, frac, side="right"))
        ref = float(gl.get("lift_ref_kg", 450.0))
        if c._type.startswith("Nuraghe a corridoio"):
            return float(((m / ref) * course * 0.37).sum())
        return float(((m / ref) * 0.37 * (1.0 / 0.9) * (course >= 1)).sum())
    is_proto = c._type.startswith("Nuraghe a corridoio")
    override = p["stages"].get("lift_override")
    if p.get("switch", {}).get("lift_ramp") and not is_proto:
        lr = p["switch"]["lift_ramp"]
        h_r = float(lr.get("h_m", 7.5))
        g = p["stages"]["geometry"]
        n_courses = p["derived"]["n_courses"]
        shares = P._cone_course_shares(g["base_diam_m"] / 2, g["top_diam_m"] / 2,
                                       g["tower_height_m"], n_courses)
        course_h = g["tower_height_m"] / n_courses
        k_above = int(np.ceil(h_r / course_h)) if course_h > 0 else 0
        frac_above = float(shares[k_above:].sum()) if k_above < n_courses else 0.0
        ramp = ramp_lift_mh(p, h_m=h_r) * c.towers if task.tower == 0 else 0.0
        return ramp + n_pieces * frac_above * \
            p["stages"]["lever_ph_per_block_course"] * (1.0 / 0.9)
    if override == "stair":
        return n_pieces * p["derived"]["lift_ph_per_piece_stair"]
    if override == "lever":
        return n_pieces * p["derived"]["lift_ph_per_piece_lever"]
    if override == "ramp":
        return ramp_lift_mh(p)
    per_piece = p["derived"]["lift_ph_per_piece_lever"] if is_proto \
        else p["derived"]["lift_ph_per_piece_stair"]
    out = n_pieces * per_piece
    tc = getattr(c, "_type_cost", None)       # 10.2/14.13: lift x height
    if tc:
        out *= tc[1]
    return out


def _cohort_ceiling(p: dict, act: list, seed: int, bound: list) -> None:
    """OP064-11 (PARAMETERS 24, 48-49) with S3 (addendum 4): the ceiling checks
    ALL communities that exist at the time (started or waiting), not the active
    cohort only. Over it: redraw every covered site's residents from
    default_rng([seed, 31337, k]), k = 1..100, then scale down proportionally.
    Builders follow the redraw unless builders_rule=fixed; block draws untouched.
    bound (a one-element list) records whether the ceiling bound."""
    ceiling = p["work_party"].get("population_ceiling")
    if ceiling is None or not act:
        return
    act = [c for c in act if c.residents is not None]
    if not act or sum(c.residents for c in act) <= ceiling:
        return
    bound[0] = True
    rt = p["work_party"]["residents_by_towers"]
    fixed = p["work_party"].get("builders_rule") == "fixed"
    for k in range(1, 101):
        rng = np.random.default_rng([seed, 31337, k])
        for c in act:
            lo, hi = rt[min(c.towers, len(rt)) - 1]
            c.residents = float(rng.uniform(lo, hi))   # C2: continuous
            if not fixed:
                c.builders = B.builders(p, c.residents)
        if sum(c.residents for c in act) <= ceiling:
            return
    total = sum(c.residents for c in act)
    if total > ceiling:
        scale = ceiling / total
        for c in act:
            c.residents = int(c.residents * scale)
            if not fixed:
                c.builders = B.builders(p, c.residents)


def _accept_prob(az: float) -> float:
    """Overflow-safe logistic for the acceptance logit."""
    return 0.0 if az > 709.0 else 1.0 / (1.0 + math.exp(az))


def _lintel_round(ctx: Context, comms, trust, c: Community, task: Task,
                  rng_by_uid, season: int) -> bool:
    """14.10: one season of the lintel move. Returns True when the task completed.

    crew = ceil(kg / pull of face 0's rule); MH = crew x the whole-route trip on
    face 0. crew <= B: the owner moves it at once. Otherwise neighbours within R_m
    (trust desc, then distance) are asked by the normal request rule up to max_asks
    per season; an acceptance commits the helper's whole party. When the hands
    suffice the labour (plus each helper's walk to the face-0 quarry) books to the
    owner's mh_lintel. After fallback_seasons of waiting the own party moves it at
    the same labour."""
    p = ctx.p
    co = p["cooperation"]
    trp = p["transport"]
    sw = p["switch"]["lintel"]
    f0 = c.faces[0]
    rails0 = f0.L > trp["long_min_haul_m"]
    pull0 = trp["f_person_kgf"] / (trp["mu_long"] if rails0 else trp["mu_short"])
    C0 = f0.C01 if rails0 else f0.C38
    if not np.isfinite(C0):
        C0 = c._C01 if rails0 else c._C38
    l3l = bool((p.get("switch", {}) or {}).get("l3_load_per_tonne"))
    trip0 = _trip(p, C0, f0.L, load_full=not l3l)   # L3 (OP106-gated)
    lintel_load = _load_mh(float(sw["kg"]) / 1000.0, p) if l3l else 0.0
    crew = math.ceil(float(sw["kg"]) / pull0)
    total = c.builders + sum(h for _, h in task.lintel_helpers)
    if total < crew:
        cand = []
        for j in ctx.neighbours[c.idx]:
            jc = comms[j]
            if j == c.idx or jc is None or jc.defector:
                continue
            if any(hj == j for hj, _ in task.lintel_helpers):
                continue
            tj = trust.get(c.idx, {}).get(j, co["trust0"])   # F14: order by -T(i->j)
            d = ctx.neigh_d[c.idx][j]
            cand.append((-tj, d, j, jc))
        cand.sort(key=lambda x: (x[0], x[1], x[2]))
        asks = 0
        for _neg, d, j, jc in cand:
            if asks >= int(sw["max_asks"]) or total >= crew:
                break
            asks += 1
            z = (co["beta0"] + co["beta1"] * trust.get(j, {}).get(c.idx, co["trust0"])
                 - co["beta2"] * backlog_days(jc, p["time"]["hours_per_day"])
                 - co["beta3"] * d / 1000.0)
            if rng_by_uid[j].random() < _accept_prob(-z):
                task.lintel_helpers.append((j, jc.builders))
                total += jc.builders
    if total < crew:
        task.lintel_wait += 1
        if task.lintel_wait >= int(sw["fallback_seasons"]):
            c.mh["lintel"] = c.mh.get("lintel", 0.0) + crew * trip0 + lintel_load
            task.mh = crew * trip0 + lintel_load
            task.done = task.mh
            _finish_task(ctx, comms, trust, {}, c, season)
            return True
        return False
    mh = crew * trip0 + lintel_load
    for j, party in task.lintel_helpers:   # helpers walk to the face-0 quarry
        d = float(np.hypot(f0.qx - ctx.coords[j][0], f0.qy - ctx.coords[j][1]))
        mh += party * _helper_walk_h(ctx, ctx.uids[j], ctx.uids[c.idx], d)
    c.mh["lintel"] = c.mh.get("lintel", 0.0) + mh
    task.mh = mh
    task.done = task.mh
    _finish_task(ctx, comms, trust, {}, c, season)
    return True


def levy_budget_mh(lv_p: dict, jc: Community, hours_day: float,
                   booked_prev: float) -> float:
    """S2 (addendum 4): the season levy budget in MH. The levied days per
    community per year may not exceed `days`; work booked beyond that in the
    previous season carries, shrinking this season's budget."""
    day_h = float(lv_p["share"]) * jc.builders * hours_day
    carry = max(0.0, booked_prev / max(day_h, 1e-9) - float(lv_p["days"]))
    return max(0.0, (float(lv_p["days"]) - carry)) * day_h


def backlog_days(c: Community, hours_day: float) -> float:
    open_mh = sum(t.mh - t.done for t in c.tasks[c.ti:] if t.mh > 0)
    return open_mh / max(c.builders * hours_day, 1e-9)


def request_round(ctx: Context, comms, trust, c: Community, task: Task,
                  rng_dec, season: int) -> None:
    """SCENARIOS.md 4.1: candidates by (skill, -trust, distance, index); first max_asks
    asked in turn; the first acceptance helps (join or handover). Relay leg 1 uses the
    same rule once per transport phase."""
    p = ctx.p
    co = p["cooperation"]
    if not co["requests"] or task.asked or task.delegated >= 0:
        return
    task.asked = True
    stage = task.stage
    dim = {"quarry": "req_quarry", "dress": "req_dress", "build": "req_build",
           "lift": "req_build"}.get(stage)   # F11: the lift is askable (build/lift)
    if dim is None:
        return
    if not c.act.get(dim, 1):
        return
    i = c.idx
    cap_stage = "build" if stage == "lift" else stage   # F11: lift hands at build's cap
    cand = []
    for j in ctx.neighbours[i]:
        if j == i:
            continue
        jc = comms[j]
        if jc is None:
            continue                      # not yet started (unphased starts trickle in)
        if jc.busy:
            continue                      # FREE: a party away on handover cannot help
        d = ctx.neigh_d[i][j]
        # SP-22 (addendum k): lift hours take no skill discount, so a lift
        # task sorts with skill_j 1.0 for every candidate
        skill_j = jc.skill(stage) \
            if (co["specialisation"] and stage != "lift") else 1.0
        tj = trust.get(i, {}).get(j, co["trust0"])   # F14: order by -T(i->j)
        cand.append((skill_j, -tj, d, j, jc))
    cand.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    asks = 0
    for skill_j, negtj, d, j, jc in cand:
        if asks >= co["max_asks"]:
            break
        asks += 1
        accept = False
        if jc.defector:
            accept = False                # defectors always refuse (no draw)
        elif co.get("accept_fixed") is not None:
            accept = rng_dec[j].random() < co["accept_fixed"]
        else:
            z = (co["beta0"] + co["beta1"] * trust.get(j, {}).get(i, co["trust0"])
                 - co["beta2"] * backlog_days(jc, p["time"]["hours_per_day"])
                 - co["beta3"] * d / 1000.0)
            z += feast_z_bonus(c, p)     # 11.2 feast attraction (asking community)
            accept = rng_dec[j].random() < _accept_prob(-z)
        if accept:
            _apply_help(ctx, comms, trust, c, jc, task, d, stage, cap_stage)
            break
        else:
            # F12: refusal by j after j had received help from i
            if co.get("trust") and c.idx in comms[j].received_from:
                tj = trust.setdefault(i, {})
                tj[j] = max(0.0, tj.get(j, co["trust0"]) - co["delta_down"])


def _apply_help(ctx: Context, comms, trust, c: Community, jc: Community,
                task: Task, d: float, stage: str, cap_stage: str | None = None) -> None:
    p = ctx.p
    co = p["cooperation"]
    i, j = c.idx, jc.idx
    if co.get("trust"):   # F13: trust moves only when trust is on
        tj = trust.setdefault(i, {})
        tj[j] = min(1.0, tj.get(j, co["trust0"]) + co["delta_up"])
    c.received_from.add(j)   # F12: j helped c (the refusal rule reads this)
    hours_day = p["time"]["hours_per_day"]
    if co["help_mode"] == "handover" and stage in ("quarry", "dress", "build", "lift"):
        task.delegated = j
        jc.busy = True
        if task.raw_rule is not None:   # F8: the helper re-prices at its own skill
            task.mh = task.raw_rule * _factor(jc, task, stage, task.tower) \
                + task.flat_mh
        # walk to the place: quarry point for quarry/dress, the site for build/lift
        f = c.faces[c.act["face"]] if stage in ("quarry", "dress") else None
        px, py = (f.qx, f.qy) if f is not None else (ctx.coords[i][0], ctx.coords[i][1])
        dj = float(np.hypot(px - ctx.coords[j][0], py - ctx.coords[j][1]))
        walk = jc.builders * _helper_walk_h(ctx, ctx.uids[j], ctx.uids[i], dj)
        task.walk_mh = walk
        c.mh["walk"] += walk
        jc.mh["given"] += walk
        c.mh["received"] += walk          # R5: island given = received
    else:  # join: hands commit for the task's remaining duration
        cs = cap_stage or stage
        cap = co["join_hands_per_block"].get(cs, 0)
        if cap:
            # F11 (reference): hands = min(B_j, per-block cap x blocks in play
            # - B_owner); blocks in play = the owner party (one block each), for
            # build the courses (6 hands/course, 16 courses) capped by the party
            if cs == "build":
                n_units = min(int(c.builders), int(p["derived"]["n_courses"]))
            else:
                n_units = int(c.builders)
            hands = min(int(jc.builders), int(cap) * n_units - int(c.builders))
            if getattr(c, "_food_cap", None) is not None:
                # 11.1: clamped at 0 when the owner is at or over the food cap
                hands = min(hands, max(0, int(c._food_cap) - c.builders))
            if hands > 0:
                # F11: a join helper also walks to the work point
                f = c.faces[c.act["face"]] if stage in ("quarry", "dress") else None
                px, py = ((f.qx, f.qy) if f is not None
                          else (ctx.coords[i][0], ctx.coords[i][1]))
                walk = hands * _helper_walk_h(ctx, ctx.uids[j], ctx.uids[i],
                                              float(np.hypot(px - ctx.coords[j][0],
                                                             py - ctx.coords[j][1])))
                c.mh["walk"] += walk
                jc.mh["given"] += walk
                c.mh["received"] += walk      # R5: island given = received
                task.hands.append((j, hands))
                if task.raw_rule:
                    # E2 (addendum 6, PM:23): the joined stage re-prices - the
                    # helpers' share at the helpers' own skill, hands-weighted;
                    # the owner's share keeps the owner's factor. Incremental:
                    # the current mixed factor covers hands already joined.
                    # (raw 0 tasks are all flat: nothing to re-price)
                    f_cur = (task.mh - task.flat_mh) / task.raw_rule
                    h_prev = sum(h for (_jh, h) in task.hands[:-1])
                    f_new = (f_cur * (c.builders + h_prev)
                             + hands * _factor(jc, task, stage, task.tower)) \
                        / (c.builders + h_prev + hands)
                    task.mh = task.raw_rule * f_new + task.flat_mh


# ---------------------------------------------------------------- Q-learning
# relay dimension {0, ...}: the file's relay_fractions lists the hand-off shares;
# 0 (whole route) is implied (SCENARIOS.md 4.1). Params-driven so tests can zero them.
def relays_of(c):
    return (0.0,) + tuple(c.p["cooperation"]["relay_fractions"])


def _near_site(c: Community) -> bool:
    """Spec addendum, 5 Nov: a site whose own dry-ground (mu 0.38) route to its
    cheapest face is at most near_site_fixed_face_m always quarries from face 0.
    The length is the sourcing winner row's L_real_m (the site's own mu-0.38
    route, stones7-aware), the same quantity the rails rule reads."""
    m = c.p["transport"].get("near_site_fixed_face_m")
    if m is None:
        return False
    return c._L_own <= float(m)


def _load_mh(tonnes: float, p: dict, half: bool = False) -> float:
    """L3 (addendum 4): loading labour = load_ph_per_t x tonnes moved, half on a
    relay leg; independent of crew size and friction."""
    rate = float(p["transport"]["load_ph_per_t"])
    return tonnes * rate * (0.5 if half else 1.0)


def _helper_walk_h(ctx: Context, src_uid: str, tgt_uid: str, dist_m: float) -> float:
    """F28 (SC 6): a helper's travel hours per person are the people sea table's
    journey when it is shorter than the direct walk; no row -> the direct walk."""
    t_walk = dist_m / ctx.p["transport"]["return_walk_ms"] / 3600.0
    t_sea = ctx.people_sea.get((src_uid, tgt_uid))
    return min(t_walk, t_sea) if t_sea is not None else t_walk


def choose_actions(c: Community, rng_dec) -> None:
    """Per tower: epsilon-greedy on every dimension with a random tie-break.
    Near sites skip the face dimension entirely: face 0, no draw consumed."""
    p = c.p
    co = p["cooperation"]
    e = co["epsilon"]
    fixed = co.get("fixed_quarry_face")
    if fixed is not None:
        c.act["face"] = int(fixed)      # A0_verify: always the cheapest face, no draw
    elif _near_site(c):
        c.act["face"] = 0               # spec addendum: near sites keep face 0
    else:
        r = rng_dec.random()
        if r < e:
            c.act["face"] = int(rng_dec.integers(len(c.faces)))
        else:
            qf = c.q_face
            best = qf.max()
            ties = np.where(qf >= best - 1e-12)[0]
            c.act["face"] = int(ties[rng_dec.integers(len(ties))]) if len(ties) > 1 else int(ties[0])
    if co.get("requests"):   # F30: no req/relay draws when requests are off
        r = rng_dec.random()
        RE = relays_of(c)
        rr = rng_dec.random()
        if rr < e:
            c.act["relay"] = RE[int(rng_dec.integers(len(RE)))]
        else:
            qr = c.q_relay
            best = qr.max()
            ties = np.where(qr >= best - 1e-12)[0]
            a = int(ties[rng_dec.integers(len(ties))]) if len(ties) > 1 else int(ties[0])
            c.act["relay"] = RE[a]
        for dim in ("req_quarry", "req_dress", "req_build"):
            rr = rng_dec.random()
            if rr < e:
                c.act[dim] = int(rng_dec.integers(2))
            else:
                q = c.q_req[dim]
                best = q.max()
                ties = np.where(q >= best - 1e-12)[0]
                c.act[dim] = int(ties[rng_dec.integers(len(ties))]) if len(ties) > 1 \
                    else int(ties[0])
    if co.get("tracks"):
        rr = rng_dec.random()
        if rr < e:
            c.act["track"] = int(rng_dec.integers(2))
        else:
            q = c.q_track
            best = q.max()
            ties = np.where(q >= best - 1e-12)[0]
            c.act["track"] = int(ties[rng_dec.integers(len(ties))]) if len(ties) > 1 else int(ties[0])
    else:
        c.act["track"] = 0


def q_update(c: Community, tower_own_mh: float) -> None:
    """Reward = -(own MH of the tower)/tonnes; alpha update on the chosen actions."""
    p = c.p
    alpha = p["cooperation"]["alpha"]
    r = -tower_own_mh / max(c.tonnes / c.towers, 1e-9)
    c.q_face[c.act["face"]] += alpha * (r - c.q_face[c.act["face"]])
    a = relays_of(c).index(c.act["relay"])
    c.q_relay[a] += alpha * (r - c.q_relay[a])
    for dim in ("req_quarry", "req_dress", "req_build"):
        c.q_req[dim][c.act[dim]] += alpha * (r - c.q_req[dim][c.act[dim]])
    if p["cooperation"].get("tracks"):
        c.q_track[c.act["track"]] += alpha * (r - c.q_track[c.act["track"]])


def maybe_imitate(ctx: Context, comms, c: Community, rng_dec) -> None:
    """p_imit per tower: copy the strategy of the cheapest-per-tonne neighbour whose cost
    is below one's own; the face is copied by matching outcrop region."""
    p = c.p
    if not p["cooperation"].get("imitation", True):
        return
    if rng_dec.random() >= p["cooperation"]["p_imit"]:
        return
    i = c.idx
    best_j, best_cost = -1, c.last_tower_cost_t
    for j in ctx.neighbours[i]:
        jc = comms[j]
        if jc is None:
            continue
        if jc.last_tower_cost_t < best_cost:
            best_cost, best_j = jc.last_tower_cost_t, j
    if best_j < 0:
        return
    src = comms[best_j]
    for dim in ("req_quarry", "req_dress", "req_build"):
        q = src.q_req[dim]
        c.act[dim] = int(q.argmax())
    c.act["relay"] = relays_of(src)[int(src.q_relay.argmax())]
    if p["cooperation"].get("tracks"):
        c.act["track"] = int(src.q_track.argmax())
    # face: my face whose region matches the source's face region; a near site
    # keeps face 0 (spec addendum: the face never changes by imitation)
    if not _near_site(c):
        want = src.faces[src.act["face"]].region
        for k, f in enumerate(c.faces):
            if f.region == want:
                c.act["face"] = k
                break


# ---------------------------------------------------------------- island simulation
def _finish_task(ctx, comms, trust, tracked, c: Community, season: int) -> None:
    """Complete the current task: book legs, credits, tracks; advance the chain."""
    task = c.tasks[c.ti]
    if task.stage == "transport" and task.leg1_helper >= 0 and task.leg1_mh > 0:
        # OP121-1 (SC:185): leg 1 was done by the helper on the helper's clock -
        # the owner never booked it as own; credit it as received/given so the
        # transport column still carries the whole route
        share = task.leg1_mh
        j = task.leg1_helper
        jc = comms[j]
        c.mh["received"] += share
        jc.mh["given"] += share
        c.mh["transport"] = c.mh.get("transport", 0.0) + share
    if task.stage == "track":
        for cell in task.cells_new:
            tracked[int(cell)] = c.idx
        # F18: the payers' shares are real tasks on their own capacity now; no
        # completion-time share booking (that path double-counted mh_track)
    c.ti += 1
    if c.ti >= len(c.tasks):
        c.finished = season
        # OP070: the block arrays are dead once the chain ends. Repairs may reopen a
        # finished site, but repair tasks never read them (and a lintel/carry task
        # mid-chain keeps the site unfinished, so the arrays stay alive there).
        c.masses = None
        c.tower_of = None
        if c.finished_first < 0:
            c.finished_first = season


def _tower_done(ctx, comms, c: Community, tower_own_mh: float) -> None:
    c.towers_built += 1
    c.last_tower_cost_t = tower_own_mh / max(c.tonnes / c.towers, 1e-9)
    q_update(c, tower_own_mh)
    rng_dec = c._rng_dec
    maybe_imitate(ctx, comms, c, rng_dec)


# ------------------------------------------------------- 10 build order (unit cohorts)
def _slice_units(units: list, k: int) -> list[list]:
    """Cut a unit list into k slices (floor(j x n/k)), merging a site's units that land
    in the same slice back into one whole-site unit at the first unit's position."""
    out = []
    for j in range(k):
        lo = int(np.floor(j * len(units) / k))
        hi = int(np.floor((j + 1) * len(units) / k)) if j < k - 1 else len(units)
        sl = units[lo:hi]
        by_site: dict = {}
        for u in sl:
            by_site.setdefault(u[0], []).append(u)
        dup = {i for i, us in by_site.items() if len(us) > 1}
        merged, seen_dup = [], set()
        for u in sl:
            if u[0] in dup:
                if u[0] in seen_dup:
                    continue
                seen_dup.add(u[0])
                merged.append((u[0], 0, by_site[u[0]][-1][2]))   # last unit's t1
            else:
                merged.append(u)
        out.append(merged)
    return out


def phase_order_units(p: dict, seed: int, ctx: Context) -> list[list]:
    """SCENARIOS 10: P10 cohorts of (site, t0, t1) build units, not site slices.

    staged (10.1): base order = the headline permutation; TWR_N >= 2 sites with
    rng([seed,4242,10]) < s split into keep (tower 0) + additions (towers 1..T);
    additions follow in rng([seed,4242,11]) order; same-slice keep/addition pairs
    merge back into one whole-site unit.
    types_first (10.2): the headline order stably reordered, the listed TYPEs first.
    emulation (10.3): cohort 1 is the headline's first cohort; each later cohort is
    drawn without replacement, p = (1 + k x T_i) / sum, T_i = sum of TWR_N over built
    sites within R_m, stream rng([seed,4242,20]).
    """
    n = ctx.n
    T = ctx.towers.astype(int)
    frac = p["time"]["phase_frac"]
    if frac is None:
        raise ValueError("switch.phase_order needs P10 cohorts (time.phase_frac)")
    k = max(1, int(round(1.0 / frac)))
    order = np.random.default_rng([seed, p["time"]["phase_stream"]]).permutation(n)
    rule = p["switch"]["phase_order"]["rule"]

    if rule == "staged":
        s = float(p["switch"]["phase_order"]["staged_share"])
        flags = np.random.default_rng([seed, 4242, 10]).random(n) < s
        staged = {int(i) for i in order if flags[i] and T[i] >= 2}
        units = []
        for i in order:
            i = int(i)
            units.append((i, 0, 1) if i in staged else (i, 0, int(T[i])))
        for i in np.random.default_rng([seed, 4242, 11]).permutation(n):
            i = int(i)
            if i in staged:
                units.append((i, 1, int(T[i])))
        return _slice_units(units, k)

    if rule == "types_first":
        want = set(p["switch"]["phase_order"]["types"])
        sel = [int(i) for i in order if ctx.types[i] in want] + \
              [int(i) for i in order if ctx.types[i] not in want]
        return _slice_units([(i, 0, int(T[i])) for i in sel], k)

    if rule == "emulation":
        kk = float(p["switch"]["phase_order"]["strength"])
        R = float(p["switch"]["phase_order"]["R_m"])
        sizes = [(int(np.floor((j + 1) * n / k)) if j < k - 1 else n)
                 - int(np.floor(j * n / k)) for j in range(k)]
        first = [int(x) for x in order[:sizes[0]]]
        built = np.zeros(n, dtype=bool)
        built[first] = True
        Tw = ctx.towers.astype(float)
        rng = np.random.default_rng([seed, 4242, 20])
        cohorts = [[(i, 0, int(T[i])) for i in first]]
        for j in range(1, k):
            unbuilt = np.flatnonzero(~built)
            size = min(sizes[j], len(unbuilt))
            if size < len(unbuilt):
                Twb = Tw * built                     # TWR_N x built-flag, island-wide
                nbrs = ctx.tree.query_ball_point(ctx.coords[unbuilt], R)
                Ti = np.array([Twb[a].sum() for a in nbrs])
                w = 1.0 + kk * Ti
                pick = rng.choice(unbuilt, size=size, replace=False, p=w / w.sum())
                coh = [int(x) for x in pick]
            else:
                coh = [int(x) for x in unbuilt]
            built[coh] = True
            cohorts.append([(i, 0, int(T[i])) for i in coh])
        return cohorts

    raise ValueError(f"unknown phase_order rule {rule!r}")


def simulate_island(p: dict, seed: int, ctx: Context, verbose: bool = False) -> dict:
    p = ctx.p   # single source of truth: the context's resolved params (D-033)
    n = ctx.n
    tech = p["stages"].get("tech_rules", True)
    co = p["cooperation"]
    timep = p["time"]
    hours_day = timep["hours_per_day"]
    season_days = timep["season_days"]
    max_seasons = timep["max_seasons"]
    rng_cohort = np.random.default_rng([seed, p["time"]["phase_stream"]])
    rng_island = np.random.default_rng([seed, 99991])

    frac = timep["phase_frac"]
    unphased = frac is None
    po = (p.get("switch", {}) or {}).get("phase_order")
    maint = (p.get("switch", {}) or {}).get("maintenance")
    rng_maint = np.random.default_rng([seed, 1401]) if maint else None
    demog = (p.get("switch", {}) or {}).get("demog")
    cohort_units = None
    if unphased:
        if po:   # 10 needs P10 cohorts; the combination never occurs in the run list
            print(f"[seed {seed}] WARNING switch.phase_order ignored: phase_frac is none",
                  flush=True)
        start_order = rng_island.permutation(n)
        cohorts = None
    elif po:
        start_order = rng_island.permutation(n)   # F35: the island stream always
        cohorts = None                            # draws the start permutation first
        cohort_units = phase_order_units(p, seed, ctx)
    else:
        start_order = rng_island.permutation(n)   # F35: same, in every mode
        order = rng_cohort.permutation(n)
        k = max(1, int(round(1.0 / frac)))
        cohorts = [order[int(np.floor(j * n / k)): int(np.floor((j + 1) * n / k))]
                   if j < k - 1 else order[int(np.floor(j * n / k)):] for j in range(k)]
    # defectors: island stream, after the start permutation, without replacement (4.1)
    nd = int(round(co.get("defector_frac", 0.0) * n))
    defectors = set()
    if nd > 0:
        defectors = set(int(x) for x in rng_island.choice(n, size=nd, replace=False))

    comms: list[Community | None] = [None] * n
    trust: dict = {}
    tracked: dict = {}
    rng_by_uid = {}
    levy_given: dict = {}   # 15.1: (season, j) -> MH levied out of j this season
    ceiling_bound = [False]   # S3: the ceiling bound at any cohort check
    ms_pool: dict | None = None   # 15.2: master-mason pool (built on first pass)
    ms = (p.get("switch", {}) or {}).get("masons") or {}
    ms_exempt = set(ms.get("exempt_types") or [])
    ms_need = ms.get("need", "tholos")
    ms_per_new = int(ms.get("per_new", 1)) if ms else 1
    for c0 in [c for c in comms if c is not None]:
        c0._mason_needs = bool(ms) and (
            (c0.towers >= 2) if ms_need == "complex"
            else (c0._type not in ms_exempt))

    def rng_dec(i):
        if i not in rng_by_uid:
            rng_by_uid[i] = np.random.default_rng([seed, ctx.uid_ints[i], 7])
        return rng_by_uid[i]

    act_defaults = {"face": 0, "relay": 0, "req_quarry": 1, "req_dress": 1,
                    "req_build": 1, "track": 0}
    def spawn(i, season, phase):
        c = setup_community(ctx, seed, i)
        c._rng_dec = rng_dec(i)
        c.started = season
        c.phase = phase
        c.defector = i in defectors
        c.act = {"tower": -1, **act_defaults}
        comms[i] = c
        return c

    # 10 unit cohorts: a unit (i, t0, t1) releases towers [t0, t1); a cohort starts
    # only when every unit of the previous cohort is complete
    f_add = None
    if cohort_units is not None and po.get("addition_crew_factor") is not None:
        f_add = float(po["addition_crew_factor"])

    def released(c, tower):
        return c.t_release is None or tower < c.t_release

    def _unit_construction_done(u):
        """SC:242/369 gate on CONSTRUCTION: a finished site stays done even while a
        section-13 repair task reopens it (repairs never gate cohorts)."""
        c = comms[u[0]]
        if c is None:
            return False
        if c.finished_first > 0:
            return True
        return c.ti >= c.task_start.get(u[2], len(c.tasks))

    def _unit_done(u):
        c = comms[u[0]]
        if c is None:
            return False
        if c.finished > 0:
            return True
        return c.ti >= c.task_start.get(u[2], len(c.tasks))

    def _spawn_unit(i, t0, t1, season, phase):
        c = comms[i]
        if c is None:
            c = spawn(i, season, phase)
        if t0 > 0 and f_add is not None:
            # 10.1: the additions' party replaces B; their tasks re-split against it
            c.builders = max(1, int(np.floor(f_add * c.B0 + 0.5)))
        if c.t_release is None or t1 > c.t_release:
            c.t_release = t1
            c.release_season = season

    done_season = np.full(n, -1, dtype=np.int64)
    leg_sums = [0.0, 0.0]   # OP155 reporting: relay leg 1 (helper) and leg 2 MH
    started = 0
    cohort_i = 0
    acc = 0.0
    season = 0
    start_rate = timep.get("start_rate")
    start_all = (unphased and (not timep.get("start_rate_used")) and start_rate == 1)

    while True:
        season += 1
        if season > max_seasons:
            break
        # ---- starts
        if unphased:
            if demog:
                # 9: exponential starts replace cohorts and the start rate
                t = season - 1
                r = float(demog["r"])
                T = float(demog["span_seasons"])
                target = n if t >= T else \
                    min(n, int(np.floor(n * np.exp(r * (t - T)) + 1e-9)))
                while started < min(target, n):
                    spawn(int(start_order[started]), season, 0)
                    started += 1
            elif start_all:
                while started < n:
                    spawn(int(start_order[started]), season, 0)
                    started += 1
            elif timep.get("start_rate_used") and start_rate:
                acc += start_rate * n
                while started < n and started < int(acc + 1e-9):
                    spawn(int(start_order[started]), season, 0)
                    started += 1
        else:
            if cohort_units is not None:
                if cohort_i < len(cohort_units):
                    go = (cohort_i == 0) or all(
                        _unit_construction_done(u)
                        for u in cohort_units[cohort_i - 1])
                    if go:
                        for (i, t0, t1) in cohort_units[cohort_i]:
                            _spawn_unit(int(i), int(t0), int(t1), season, cohort_i)
                        cohort_i += 1
                        _seen = {}
                        for u in cohort_units[cohort_i - 1]:
                            _seen[int(u[0])] = comms[int(u[0])]
                        _cohort_ceiling(p, [c for c in comms if c is not None],
                                        seed, ceiling_bound)
            elif cohort_i < len(cohorts):
                go = (cohort_i == 0) or all(
                    comms[j] is not None and comms[j].finished_first > 0
                    for j in cohorts[cohort_i - 1])
                if go:
                    for j in cohorts[cohort_i]:
                        spawn(int(j), season, cohort_i)
                    cohort_i += 1
                    _cohort_ceiling(p, [c for c in comms if c is not None],
                                    seed, ceiling_bound)
        # ---- 13 collapse and repair: island stream, sites in index order. Draws run
        # while construction is under way; exposure after the island end is the
        # post-hoc formula below (otherwise the island never terminates)
        if maint and not all(c is not None and c.finished_first > 0 for c in comms):
            for c in sorted((c for c in comms if c is not None), key=lambda x: x.idx):
                n_c = int(rng_maint.binomial(c.towers_built,
                                             float(maint["p_collapse"])))
                if n_c > 0:
                    # mean charged MH per finished tower, live (mh["total"] is an
                    # end-of-run D-030 recomposition, not a running total);
                    # OP121-3: walk is a column only, never charged MH (SC:938)
                    charged = (c.mh["own"] + c.mh["received"]
                               + c.mh["setup"] + c.mh["track"])
                    mean_t = charged / max(c.towers_built, 1)
                    task = Task("build", c.towers + getattr(c, "n_units", 0),
                                float(maint["repair_frac"]) * mean_t * n_c)
                    task.repair = True
                    task.solo = True
                    task.mh_key = "repair"
                    c.tasks.append(task)   # repairs never gate cohorts (SC:242/369)
                    if c.finished > 0:
                        c.finished = -1   # reopens: repairs run after occupation
        # ---- 15.2 master masons: pool build (once), FIFO assignment, growth
        if ms and ms_pool is None:
            reg = ms.get("regions")
            need_towers = sum(c.towers for c in comms if c is not None
                              and c._mason_needs)
            ms_pool = {"queue": [], "masters": [], "slots": None}
            if reg:
                slots = {}
                per_region = {}
                for c in comms:
                    if c is not None and c._mason_needs:
                        per_region.setdefault(c._mason_region, 0)
                        per_region[c._mason_region] += c.towers
                for reg_id, tw in per_region.items():
                    p0 = max(1, round(float(ms.get("pool0", 0)) * tw
                                      / max(need_towers, 1)))
                    slots[reg_id] = p0 + tw // ms_per_new + 1
                ms_pool["slots"] = slots
                for reg_id in slots:
                    p0 = max(1, round(float(ms.get("pool0", 0))
                                      * per_region.get(reg_id, 0)
                                      / max(need_towers, 1)))
                    for _ in range(p0):
                        ms_pool["masters"].append({"region": reg_id, "at": -1,
                                                   "free": True, "vaults": 0})
            else:
                ms_pool["slots"] = int(ms.get("pool0", 0)) + need_towers \
                    // ms_per_new + 1
                for _ in range(int(ms.get("pool0", 0))):
                    ms_pool["masters"].append({"region": None, "at": -1,
                                               "free": True, "vaults": 0})
        if ms and ms_pool is not None:
            # 15.2: a site queues FOR ITS PENDING VAULT PART ("then the site
            # queues (first in, first out) for the nearest free master"), so
            # entries carry the task they queued on. A purge first drops any
            # whose vault task is no longer the site's current task (R022: the
            # vault completed under help or the site's own builders while every
            # master was busy; handing a master to the dead entry indexed
            # c.tasks[c.ti] past the end and crashed the island).
            alive = []
            for cidx, qtask in ms_pool["queue"]:
                c = comms[cidx]
                if c is None or c.finished >= 0 or c.ti >= len(c.tasks) \
                        or c.tasks[c.ti] is not qtask:
                    continue
                alive.append((cidx, qtask))
            ms_pool["queue"] = alive
            # queue sites whose chain head is a vault task without a master
            for c in comms:
                if c is None or not c._mason_needs or c.finished >= 0 \
                        or c.ti >= len(c.tasks):
                    continue
                t = c.tasks[c.ti]
                if getattr(t, "needs_master", False) and not t.holds_master \
                        and not getattr(t, "queued", False):
                    ms_pool["queue"].append((c.idx, t))
                    t.queued = True
            # free masters take the nearest queued site (FIFO order, nearest wins)
            for mi, m_ in enumerate(ms_pool["masters"]):
                if not m_["free"]:
                    continue
                reg = m_["region"]
                best, bd = None, None
                for qi, (cidx, qtask) in enumerate(list(ms_pool["queue"])):
                    c = comms[cidx]
                    if reg is not None and c._mason_region != reg:
                        continue
                    mx = m_["at"] if m_["at"] >= 0 else cidx
                    d = float(np.hypot(ctx.coords[mx][0] - ctx.coords[cidx][0],
                                       ctx.coords[mx][1] - ctx.coords[cidx][1]))
                    if bd is None or d < bd:
                        best, bd = qi, d
                if best is not None:
                    cidx, qtask = ms_pool["queue"].pop(best)
                    m_["free"] = False
                    m_["at"] = cidx
                    c = comms[cidx]
                    qtask.holds_master = True
                    if m_["vaults"] > 0:   # first job has no walk
                        mx = m_["at"] if m_["at"] >= 0 else cidx
                        walk = float(np.hypot(ctx.coords[mx][0] - ctx.coords[cidx][0],
                                              ctx.coords[mx][1] - ctx.coords[cidx][1])) \
                            / p["transport"]["return_walk_ms"] / 3600.0
                        c.mh["masons"] = c.mh.get("masons", 0.0) + walk
                        # OP179: the walk lives in the masons bucket only - the
                        # end-of-run total now sums the buckets, so a direct
                        # total add would double-count it

        active = [c for c in comms if c is not None and c.finished < 0]
        # keep going while cohorts remain to start (empty leading cohorts on tiny
        # test islands: floor(j n/10) slices are empty when n < 10)
        more_starts = ((cohort_units is not None and cohort_i < len(cohort_units))
                       or (not unphased and cohorts is not None
                           and cohort_i < len(cohorts)))
        if not active and not more_starts:
            break
        for c in active:
            c.allies_now = {j for j in ctx.neighbours[c.idx]
                            if comms[j] is not None and _allied(trust, c.idx, j, comms, co)}
        # ---- delegated pre-pass (handover tasks run on the helper's capacity)
        for c in active:
            task = c.tasks[c.ti] if c.ti < len(c.tasks) else None
            if task is not None and task.delegated >= 0 and released(c, task.tower):
                jc = comms[task.delegated]
                prog = min(task.mh - task.done,      # F8: mh already at the helper's
                           jc.builders * hours_day * season_days)
                task.done += prog
                c.mh["received"] += prog
                c.mh[task.stage] = c.mh.get(task.stage, 0.0) + prog
                c.mh[f"help_{task.stage}"] = c.mh.get(f"help_{task.stage}", 0.0) + prog
                jc.mh["given"] += prog
                # 7b: the handover is helper hours on this task
                task.help_mh += prog
                task.help_by[task.delegated] = \
                    task.help_by.get(task.delegated, 0.0) + prog
                if task.done >= task.mh - 1e-6:
                    _award_stage_credit(comms, c, task)
                    _finish_task(ctx, comms, trust, tracked, c, season)
                    comms[task.delegated].busy = False   # the party comes home
        # ---- main pass, sites in index order
        for c in sorted(active, key=lambda x: x.idx):
            if c.finished >= 0:
                continue
            task = c.tasks[c.ti] if c.ti < len(c.tasks) else None
            if task is None or task.delegated >= 0 or c.busy or not released(c, task.tower):
                continue
            cap_left = c.builders * hours_day * season_days
            while cap_left > 1e-9 and c.ti < len(c.tasks):
                task = c.tasks[c.ti]
                if not released(c, task.tower):
                    break   # parked unit (10): keep done, additions cohort not started
                # F10: the tower start fires inside the work loop, so a tower
                # entered mid-season carries its own face/requests. F8 prices the
                # tower's rule tasks here: raw x min(skill, learning^t) + flat;
                # prices hold for the tower even if skill grows while it runs
                if c.act.get("tower") != task.tower:
                    c.act = {"tower": task.tower, **act_defaults}
                    choose_actions(c, c._rng_dec)
                    if co.get("tracks") and c.act.get("track") == 1:
                        _make_track_task(ctx, comms, trust, tracked, c, task.tower)
                    for tt in c.tasks:
                        if tt.tower == task.tower and tt.raw_rule is not None \
                                and tt.mh < 0:
                            tt.mh = tt.raw_rule * _factor(c, tt, tt.stage, tt.tower) \
                                + tt.flat_mh
                if task.lintel:
                    # 14.10: completes inside the round or the build waits;
                    # F31: the move's labour works through the season capacity
                    if _lintel_round(ctx, comms, trust, c, task, rng_by_uid, season):
                        cap_left = max(0.0, cap_left - task.mh)
                        continue
                    break
                if task.delegated >= 0:
                    break
                # tower transport face/relay known; compute mh under current tracks
                if task.mh < 0:
                    jc_leg = comms[task.leg1_helper] \
                        if task.leg1_helper >= 0 else None
                    if task.fill_carry:
                        # 14.7: rubble tonnes x 20 kg baskets x max(L, min haul) x
                        # 0.000444 (addendum 3: the floor reads the param);
                        # sea faces take face 0's L
                        f_c = c.faces[c.act["face"]]
                        L_c = f_c.L if not f_c.sea else c.faces[0].L
                        task.mh = task.aux * 1000.0 / 20.0 * \
                            max(L_c, p["transport"]["min_haul_flatm"]) * 0.000444
                    elif task.stage == "lift":
                        # SP-22 (addendum k): priced UNDISCOUNTED; the stored
                        # tower-start factor reads 1.0. Pieces (sea cuts)
                        # finalize here
                        task.mh = tower_lift_mh(c, task) * getattr(
                            task, "price_disc", _disc(c, "lift", task.tower))
                    else:
                        task.mh = tower_transport(ctx, c, task, tracked, jc_leg)
                    if task.stage == "transport" and task.leg1_mh > 0 \
                            and task.leg1_helper >= 0:
                        leg_sums[0] += task.leg1_mh
                        leg_sums[1] += task.mh
                    # OP155: a task priced at or below its done hours completes
                    # this pass - it never blocks the site (the R038 stall)
                    if 0 <= task.mh <= task.done:
                        task.done = task.mh
                # setup charge on a fresh quarry region (never skill-discounted)
                if task.stage == "quarry" and not getattr(task, "setup_done", False):
                    f = c.faces[c.act["face"]]
                    task.setup_done = True
                    if f.region >= 0 and f.region not in c.opened:
                        allies_open = False
                        if co.get("shared_quarry"):
                            for j in ctx.neighbours[c.idx]:
                                if comms[j] is not None and \
                                        f.region in comms[j].opened and \
                                        _allied(trust, c.idx, j, comms, co):
                                    allies_open = True
                                    break
                        if not allies_open:
                            c.mh["setup"] += co["setup_mh"]   # mh_setup column (D-030)
                            cap_left -= co["setup_mh"]
                            task.own_mh += co["setup_mh"]     # F21: the Q reward sees it
                            c.opened.add(f.region)
                # relay leg 1 negotiation (transport stage)
                if task.stage == "transport" and not task.solo \
                        and c.act.get("relay", 0) > 0 \
                        and not task.leg1_asked:
                    task.leg1_asked = True
                    _leg1_round(ctx, comms, trust, c, task)
                    tech_on = p["stages"].get("tech_rules", True) is not None
                    if task.leg1_helper >= 0 and tech_on:
                        # tech path: leg 1 prices at the face's own dry/rails
                        # rule (OP121-1: the helper hauls leg 1 on its clock,
                        # the owner leg 2 only)
                        task.leg1_mh = _leg1_split(c, task)
                        if task.leg1_mh > 0:
                            task.mh = max(task.done,
                                          task.mh - task.leg1_mh)
                    if task.leg1_helper >= 0 and not tech_on:
                        # base path (SC:122/126, OP155): leg 1 prices under the
                        # HELPER's allied tracks and the owner's task becomes
                        # leg 2 directly - never total minus leg 1. The
                        # transport task priced whole-route earlier this pass
                        # (pricing precedes the negotiation), so re-price now.
                        task.mh = max(task.done,
                                      tower_transport(ctx, c, task, tracked,
                                                      comms[task.leg1_helper]))
                        if task.leg1_mh > 0:
                            leg_sums[0] += task.leg1_mh
                            leg_sums[1] += task.mh
                        walk = _leg1_walk(ctx, comms, c, task)
                        task.leg1_walk = walk
                        c.mh["walk"] += walk
                        comms[task.leg1_helper].mh["given"] += walk
                        c.mh["received"] += walk   # R5: island given = received
                # 15.1 levy: seats draft the first eligible neighbour once per task
                if getattr(c, "_levy_list", None) and task.levy_j < 0 \
                        and task.stage in ("quarry", "dress", "build"):
                    lv_p = p["switch"]["levy"]
                    for j in c._levy_list:
                        jc = comms[j]
                        if jc is None or jc.defector:
                            continue
                        # S2 (addendum 4): the budget shrinks by the prior
                        # season's excess days (the work actually booked then)
                        budget = levy_budget_mh(
                            lv_p, jc, hours_day,
                            levy_given.get((season - 1, j), 0.0))
                        if levy_given.get((season, j), 0.0) >= budget:
                            continue
                        hands_l = min(int(float(lv_p["share"]) * jc.builders),
                                      int(co["join_hands_per_block"].get(task.stage, 0)))
                        if hands_l <= 0:
                            break   # first eligible j taken; hands cap empties it
                        task.hands.append((j, hands_l))
                        task.levy_j = j
                        break
                # request round for the stage (ties variant when networks are on);
                # 13/14.7: repairs and fill carry get no help; F33: a levied task
                # skips its own ask round (one levied community per task, SC:633)
                if not task.repair and not task.solo and task.levy_j < 0:
                    if ctx.ties is not None:
                        request_round_networks(ctx, comms, trust, c, task, rng_by_uid)
                    else:
                        request_round(ctx, comms, trust, c, task, rng_by_uid, season)
                if task.delegated >= 0:
                    break   # the helper performs it from next season's pre-pass
                # work the task (F8: the price already carries the performer's
                # skill discount; the work rate itself is unskilled)
                stage = task.stage
                hands_extra = sum(h for (_, h) in task.hands)
                masters_here = sum(1 for m_ in ms_pool["masters"]
                                   if ms_pool is not None and not m_["free"]
                                   and m_["at"] == c.idx) \
                    if getattr(task, "needs_master", False) else 0
                total_hands = c.builders + hands_extra + masters_here
                rate_h = total_hands * hours_day
                if task.mh <= task.done:
                    # OP155: priced at or below its done hours (e.g. a relay
                    # whose floored leg 1 met the whole route) - the task
                    # completes this pass with zero work, it never blocks
                    days = 0.0
                elif rate_h <= 0:
                    break
                else:
                    days = min((task.mh - task.done) / rate_h,
                               cap_left / (c.builders * hours_day),
                               float(season_days))
                own_h = c.builders * hours_day * days
                help_h = hands_extra * hours_day * days
                task.done += rate_h * days
                # OP121-1 (PM:156): helper hands shorten the stage - the owner's
                # own capacity drains only the owner-party hours
                cap_left -= c.builders * hours_day * days
                c.mh["own"] += own_h
                task.own_mh += own_h
                if task.mh_key:
                    # F24: bucket tasks book their own bucket only, never
                    # mh_own - the repair mean reads construction MH only.
                    # OP179 (SC:563): the fill carry is owner-only TRANSPORT
                    # work, so its hours also book to mh_transport and stay in
                    # mh_own (counted once in mh_total via own, shown in both
                    # the transport and fillcarry columns)
                    c.mh[task.mh_key] = c.mh.get(task.mh_key, 0.0) + own_h
                    if task.mh_key == "fillcarry":
                        c.mh["transport"] = c.mh.get("transport", 0.0) + own_h
                    else:
                        c.mh["own"] -= own_h
                else:
                    c.mh[stage] = c.mh.get(stage, 0.0) + own_h + help_h
                if stage == "track":
                    # F18/D-030: the buckets stay disjoint - track work books to
                    # mh_track only (the stage branch above already put own_h +
                    # help_h there), never into mh_own
                    c.mh["own"] -= own_h
                for (j, _h) in task.hands:
                    jc = comms[j]
                    share = help_h / max(len(task.hands), 1)
                    jc.mh["given"] += share
                    c.mh["received"] += share
                    hs = f"help_{stage}"              # R7: help per stage
                    c.mh[hs] = c.mh.get(hs, 0.0) + share
                    if j == task.levy_j:   # 15.1: counts against j's season budget
                        levy_given[(season, j)] = levy_given.get((season, j), 0.0) \
                            + share
                    # 7b: cumulative helper hours decide the credit winner
                    task.help_mh += share
                    task.help_by[j] = task.help_by.get(j, 0.0) + share
                if task.done >= task.mh - 1e-6:
                    _award_stage_credit(comms, c, task)
                    if getattr(task, "needs_master", False) and ms_pool:
                        for m_ in ms_pool["masters"]:
                            if not m_["free"] and m_["at"] == c.idx:
                                m_["free"] = True
                                m_["vaults"] += 1
                                if ms_per_new > 0 and m_["vaults"] % ms_per_new == 0:
                                    slots = ms_pool["slots"]
                                    lim = (slots.get(c._mason_region)
                                           if isinstance(slots, dict) else slots)
                                    if len(ms_pool["masters"]) < lim:
                                        ms_pool["masters"].append(
                                            {"region": c._mason_region,
                                             "at": c.idx, "free": True,
                                             "vaults": 0})
                                break
                    _finish_task(ctx, comms, trust, tracked, c, season)
                    # tower finished? (13: repairs earn no tower credit)
                    tower = task.tower
                    if not task.repair and \
                            (c.ti >= len(c.tasks) or c.tasks[c.ti].tower != tower):
                        tower_own = sum(t.own_mh for t in c.tasks if t.tower == tower)
                        _tower_done(ctx, comms, c, tower_own)
        # OP155: the first-finish record sweeps ALL communities - a site whose
        # last task was delegated finishes inside the helper pre-pass, leaves
        # the active set, and its season would otherwise never be recorded
        for c in comms:
            if c is not None and c.finished >= 0 and done_season[c.idx] < 0:
                done_season[c.idx] = c.finished   # first finish (repairs may reopen)
        # stop when construction is complete everywhere and repairs have drained
        # (draws stop once construction is done, so this terminates)
        if all(c is not None and c.finished_first > 0 and c.finished > 0
               for c in comms):
            break

    for c in comms:
        if c is not None and c.finished < 0:
            c.finished = -1
    island_end = max((c.finished for c in comms if c is not None and c.finished > 0),
                     default=0)
    # OP179 (R019 finding): report island seasons as the max FIRST finish, as
    # every other row does; the repair tail (repairs extend occupancy past the
    # last first finish) is reported separately, not folded into the clock
    total_seasons = max((c.finished_first for c in comms
                         if c is not None and c.finished_first > 0), default=0)
    repair_tail = island_end - total_seasons
    for c in comms:   # 13: report the FIRST finish (repairs may extend occupancy)
        if c is not None and c.finished_first > 0:
            c.finished = c.finished_first
    repair_expected = 0.0
    # SC:487 + SC:938 (OP245 item 1, superseding the OP121-3/OP179 revision):
    # repair is recorded in mh_repair, NEVER in mh_total, and the island
    # total is Sum mh_total - so the repair bucket stays out of the sum.
    # The walk is part of received; the lintel/masons buckets stay in total
    # (their specs charge them to construction), disjoint from mh_own
    # (drained at booking). The fill carry stays in mh_own (SC:563: it is
    # owner-only transport work, booked to mh_transport as well); the found
    # figure is informational only (its hours are inside own via the 14.5
    # quarry flat), never summed again.
    for c in comms:
        if c is not None:
            c.mh["total"] = (c.mh["own"] + c.mh["received"] + c.mh["setup"]
                             + c.mh["track"] + c.mh.get("lintel", 0.0)
                             + c.mh.get("masons", 0.0))
    if maint:   # 13 post-hoc: expected repair over the remaining occupation, days/90
        season_days_d = p["time"]["season_days"]
        for c in comms:
            if c is None or c.finished_first < 0 or c.towers == 0:
                continue
            # F25: end/finish are SEASONS; days = seasons x season_days; the
            # divisor is the fixed 90 (occupation years)
            rem = max(0.0, float(maint["occupation_years"])
                      - ((island_end - c.finished_first) * season_days_d + 1) / 90.0)
            repair_expected += (float(maint["p_collapse"])
                                * float(maint["repair_frac"])
                                * (c.mh["total"] / c.towers) * rem)
    mh_by_stage = {s: float(sum(c.mh.get(s, 0.0) for c in comms if c is not None))
                   for s in STAGES}
    # L5 (redefined 5 Nov): island_years_p95 = the ISLAND-WIDE 95th percentile
    # of site finish seasons, one number per seed (<= the calendar span)
    fins_all = [c.finished_first for c in comms
                if c is not None and c.finished_first > 0]
    p95_total = float(np.percentile(np.asarray(fins_all, dtype=float), 95)) \
        if fins_all else 0.0
    # S1 (addendum 4): relays chosen (a tower's transport chose a relay) vs
    # relays made (a leg-1 hand-off executed), as shares of towers
    towers_all = relays_chosen = relays_made = 0
    for c in comms:
        if c is None:
            continue
        for t in c.tasks:
            if t.stage == "transport" and not t.fill_carry and not t.lintel \
                    and not t.repair and t.tower < c.towers:
                towers_all += 1
                if c.act.get("relay", 0) > 0:
                    relays_chosen += 1
                if t.leg1_helper >= 0:
                    relays_made += 1
    return {
        "seed": seed,
        "total_seasons": int(total_seasons),
        "repair_tail_seasons": float(repair_tail),
        "done_season": done_season,
        "mh_by_stage": mh_by_stage,
        # R2: the island total is the sum of the per-site mh_total (D-030 sums)
        "total_mh": float(sum(c.mh["total"] for c in comms if c is not None)),
        "repair_expected": float(repair_expected),
        "island_years_p95": float(p95_total),
        "relay_share_chosen": (relays_chosen / towers_all) if towers_all else 0.0,
        "relay_share_made": (relays_made / towers_all) if towers_all else 0.0,
        "mh_relay_leg1": float(leg_sums[0]),
        "mh_relay_leg2": float(leg_sums[1]),
        "ceiling_binding": bool(ceiling_bound[0]),
        "levy_ledger": {f"{s}|{j}": mh for (s, j), mh in levy_given.items()},
        "comms": comms,
    }


# ---------------------------------------------------------------- help pieces
def _make_track_task(ctx, comms, trust, tracked, c: Community, tower: int) -> None:
    """4.3: a track task after dress when the track dimension chose 1; covers the chosen
    route's cells not yet tracked; cost split equally among the owner and its
    non-defector allies within R_m (owner task = its share; helper shares booked at
    completion; non-owners walk to the quarry at creation)."""
    p = ctx.p
    co = p["cooperation"]
    uid = ctx.uids[c.idx]
    if ctx.paths is None or f"paths::{uid}" not in ctx.paths:
        return
    f = c.faces[c.act["face"]]
    if f.sea or f.k < 0:
        return
    paths = ctx.paths[f"paths::{uid}"]
    offs = ctx.paths[f"offs::{uid}"]
    cells_all = paths[offs[f.k]:offs[f.k + 1]]
    cells = cells_all[:-1]   # SC:191: the cells pricing tests, not the site cell
    new = [int(u) for u in cells if int(u) not in tracked]
    if not new:
        return
    # SC:192: the cost reads each new move's length (30 m or 30*sqrt(2) m)
    rr, cc = cells_all // GRID_W, cells_all % GRID_W
    dr, dc = np.abs(np.diff(rr)), np.abs(np.diff(cc))
    lens = np.where((dr + dc) == 2, 30.0 * np.sqrt(2.0), 30.0)
    idx_of = {int(u): i for i, u in enumerate(cells)}
    cost = co["track_cost_mh_per_m"] * float(sum(lens[idx_of[u]] for u in new))
    payers = [c.idx] + sorted(j for j in c.allies_now if not comms[j].defector)
    share = cost / len(payers)
    tt = Task("track", tower, share)
    tt.cells_new = new
    tt.payers = [(j, share) for j in payers]
    for j in payers[1:]:
        jc = comms[j]
        walk = (jc.builders
                * _helper_walk_h(ctx, ctx.uids[j], ctx.uids[c.idx],
                                 float(np.hypot(f.qx - ctx.coords[j][0],
                                                f.qy - ctx.coords[j][1]))))
        c.mh["walk"] += walk
        jc.mh["given"] += walk
        c.mh["received"] += walk              # R5: island given = received
        # F18: each payer owns a REAL track task on its own capacity (the payer's
        # tower number keeps its release gate and act context); the shares were
        # booked here before, double-counting against the owner's received
        pt = Task("track", jc.tasks[jc.ti].tower if jc.ti < len(jc.tasks) else 0,
                  share)
        pt.solo = True
        jc.tasks.insert(min(jc.ti + 1, len(jc.tasks)), pt)
    # insert after the tower's dress task (or right after quarry when dress is absent)
    ins = next((i for i, t in enumerate(c.tasks)
                if t.tower == tower and t.stage == "dress"), 0) + 1
    ins = max(ins, c.ti + 1)
    c.tasks.insert(ins, tt)


def _allied(trust, i: int, j: int, comms, co: dict) -> bool:
    """Allied = mutual trust >= threshold (4.1)."""
    t = co["alliance_threshold"]
    return (trust.get(i, {}).get(j, co["trust0"]) >= t
            and trust.get(j, {}).get(i, co["trust0"]) >= t)


def _leg1_round(ctx: Context, comms, trust, c: Community, task: Task) -> None:
    """Relay leg 1: one helper by the request rule; handover mode adds the walk to the
    quarry point; join mode commits the helper's hands to leg 1 (booked at completion).
    F15: no relay at all on routes under relay_min_flatm (300 flat-m)."""
    p = ctx.p
    co = p["cooperation"]
    if not co["requests"]:
        return
    f = c.faces[c.act["face"]]
    tech_on = p["stages"].get("tech_rules", True) is not None
    if tech_on:
        rails = getattr(c, "_rule_rails", None)
        if rails is None:
            rails = c._L_own > p["transport"]["long_min_haul_m"]
        C = f.C01 if rails else f.C38
        if not np.isfinite(C):
            C = c._C01 if rails else c._C38
    else:
        # SC:122: the base prices at mu 0.3 - the dry/rails rule is not used
        C = f.C30
    if not f.sea and C < float(co["relay_min_flatm"]):
        return
    i = c.idx
    nets = p.get("networks") or {}
    cand = []
    if nets.get("on"):
        # SC:267/269-270 (OP245 item 11): requests run ONLY along ties, and
        # P_none (networks.all = none) has no ties at all, so no leg-1
        # hand-offs (the old round asked the island-wide R_m neighbours in
        # every network row, so P_none still handed off on 0.1496 of towers).
        # Candidates and order mirror request_round_networks: the move tie
        # set at reach hops, ties first ordered by hops, distance, index,
        # then the P_D7 non-tied fallback within R_m on the logit
        hops = ctx.ties.reach
        tie_c = [(h, j) for (h, j) in
                 ctx.ties.neighbours_within(i, "move", hops)
                 if (i, j) not in c.tie_removed and comms[j] is not None]
        tie_set = {(i, j) for (_, j) in tie_c}
        for h, j in tie_c:
            jc = comms[j]
            if jc.busy:
                continue
            d = ctx.neigh_d[i].get(j)
            if d is None:
                d = float(np.hypot(ctx.coords[i][0] - ctx.coords[j][0],
                                   ctx.coords[i][1] - ctx.coords[j][1]))
            cand.append((0, h, d, j, jc, True))
        if co.get("trust"):   # P_D7: non-tied communities within R_m, logit
            for j in ctx.neighbours[i]:
                if j == i or (i, j) in tie_set or comms[j] is None \
                        or comms[j].busy:
                    continue
                cand.append((1, 9999, ctx.neigh_d[i][j], j, comms[j], False))
    else:
        for j in ctx.neighbours[i]:
            if j == i:
                continue
            jc = comms[j]
            if jc is None or jc.busy:
                continue
            d = ctx.neigh_d[i][j]
            tj = trust.get(i, {}).get(j, co["trust0"])   # F14: order by -T(i->j)
            cand.append((-tj, 0, d, j, jc, False))
    cand.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    p_tie = float(nets.get("p_tie", 0.9))
    asks = 0
    for _, h, d, j, jc, is_tie in cand:
        if asks >= co["max_asks"]:
            break
        asks += 1
        if jc.defector:
            accept = False
        elif is_tie:
            accept = jc._rng_dec.random() < p_tie   # ties: p_tie, no trust updates
        elif co.get("accept_fixed") is not None:
            accept = jc._rng_dec.random() < co["accept_fixed"]
        else:
            z = (co["beta0"] + co["beta1"] * trust.get(j, {}).get(i, co["trust0"])
                 - co["beta2"] * backlog_days(jc, p["time"]["hours_per_day"])
                 - co["beta3"] * d / 1000.0)
            z += feast_z_bonus(c, p)     # 11.2 feast attraction (FREE: leg-1 counts
            # as a request: same logit, not the ties variant)
            accept = jc._rng_dec.random() < _accept_prob(-z)
        if accept:
            if is_tie and h >= 2:
                # F27 (SC:278): an onward hop books the broker's walk per leg
                # on acceptance, there and back, charged to the owner - the
                # leg-1 hand-off asks along the same move ties (SC:269), so it
                # owes the same charge (OP271 finding 9)
                w = float(h) * 2.0 * d / p["transport"]["return_walk_ms"] / 3600.0
                c.mh["walk"] += w
                c.mh["received"] += w      # R5: island given = received
            if co.get("trust") and not is_tie:
                tj = trust.setdefault(i, {})
                tj[j] = min(1.0, tj.get(j, co["trust0"]) + co["delta_up"])
            c.received_from.add(j)
            task.leg1_helper = j
            break
        if is_tie:
            # ties convention: refusals count toward tie_loss_refusals
            k = (i, j)
            c.tie_refusals[k] = c.tie_refusals.get(k, 0) + 1
            if nets.get("tie_loss_refusals") and \
                    c.tie_refusals[k] >= int(nets["tie_loss_refusals"]):
                c.tie_removed.add(k)
                comms[j].tie_removed.add((j, i))
        elif co.get("trust") and c.idx in comms[j].received_from:
            tj = trust.setdefault(i, {})
            tj[j] = max(0.0, tj.get(j, co["trust0"]) - co["delta_down"])


def request_round_networks(ctx: Context, comms, trust, c: Community, task: Task,
                           rng_dec) -> None:
    """SCENARIOS.md 7: requests along ties. Candidates from the stage's tie set (all /
    stone for quarry+dress / move for relay leg 1 + transport / build for build), reach
    hops (BFS, candidates ordered by hops, distance, index), first max_asks asked.
    Acceptance on a tie: rng_j < p_tie (0.9); no trust update; defectors refuse (no
    draw). tie_loss_refusals: the i-j tie leaves every stage set after 2 refusals of i
    by j. Each onward hop (h >= 2) books broker_people = 1 walk there and back to the
    owner (accounting only). P_D7 (cooperation.trust on): tie candidates first, then
    non-tied communities within R_m on the trust logit with trust updates."""
    p = ctx.p
    co = p["cooperation"]
    nets = p["networks"]
    if not co["requests"] or task.asked or task.delegated >= 0:
        return
    task.asked = True
    stage = task.stage
    dim = {"quarry": "req_quarry", "dress": "req_dress", "build": "req_build"}.get(stage)
    if dim is None or not c.act.get(dim, 1):
        return
    i = c.idx
    role = {"quarry": "stone", "dress": "stone", "transport": "move",
            "build": "build"}.get(stage, "all")
    hops = ctx.ties.reach
    cands = [(h, j) for (h, j) in ctx.ties.neighbours_within(i, role, hops)
             if (i, j) not in c.tie_removed and comms[j] is not None]
    tie_set = {(i, j) for (_, j) in cands}
    cand = []
    for h, j in cands:
        jc = comms[j]
        if jc.busy:
            continue
        # gate fix (5 Nov): a tie partner may lie beyond the R_m neighbourhood
        d = ctx.neigh_d[i].get(j)
        if d is None:
            d = float(np.hypot(ctx.coords[i][0] - ctx.coords[j][0],
                               ctx.coords[i][1] - ctx.coords[j][1]))
        # F26: tie candidates order by hops, distance, index (skill never sorts)
        cand.append((0 if (i, j) in tie_set else 1, h, d, j, jc, (i, j) in tie_set))
    if co.get("trust"):
        for j in ctx.neighbours[i]:          # P_D7: non-tied fallback with the logit
            if j == i or (i, j) in tie_set or comms[j] is None or comms[j].busy:
                continue
            d = ctx.neigh_d[i][j]
            cand.append((1, 9999, d, j, comms[j], False))
    cand.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    p_tie = float(nets.get("p_tie", 0.9))
    asks = 0
    for is_tie_flag, h, d, j, jc, is_tie in cand:
        if asks >= co["max_asks"]:
            break
        asks += 1
        if jc.defector:
            accept = False
        elif is_tie:
            accept = rng_dec[j].random() < p_tie
        elif co.get("trust"):
            z = (co["beta0"] + co["beta1"] * trust.get(j, {}).get(i, co["trust0"])
                 - co["beta2"] * backlog_days(jc, p["time"]["hours_per_day"])
                 - co["beta3"] * d / 1000.0)
            accept = rng_dec[j].random() < _accept_prob(-z)
        else:
            accept = False
        if accept:
            # F27: an onward hop books the broker's walk per leg on ACCEPTANCE
            # (there and back per hop, straight-line legs), never at ask time
            if is_tie_flag == 0 and h >= 2:
                w = float(h) * 2.0 * d / p["transport"]["return_walk_ms"] / 3600.0
                c.mh["walk"] += w
                c.mh["received"] += w      # R5: island given = received
            _apply_help(ctx, comms, trust, c, jc, task, d, stage)
            break
        if is_tie:
            k = (i, j)
            c.tie_refusals[k] = c.tie_refusals.get(k, 0) + 1
            if nets.get("tie_loss_refusals") and                     c.tie_refusals[k] >= int(nets["tie_loss_refusals"]):
                c.tie_removed.add(k)
                comms[j].tie_removed.add((j, i))
                # N3: the pair lives on both communities; the shared ctx.ties
                # adjacency is never mutated (seeds must not see each other)
        elif co.get("trust") and c.idx in comms[j].received_from:
            tj = trust.setdefault(i, {})
            tj[j] = max(0.0, tj.get(j, co["trust0"]) - co["delta_down"])


def _leg1_split(c: Community, task: Task) -> float:
    """F15: relay leg 1 priced on the OWNER's rule (PARAMETERS 12/13/22). The hand-off
    sits at the chosen fraction of the route's drag cost; the leg pays half the
    load/unload and has no minimum; crews at the owner's pull (haul_profile pull_kg
    or f/mu by the site's rails rule). With load_ph_per_t the loading labour books
    once per tower on the owner's task (OP072-F22), so the leg share is drag+walk
    only. 0 when no relay, a sea face, or a route under relay_min_flatm."""
    p = c.p
    tr = p["transport"]
    relay = c.act.get("relay", 0.0)
    if relay <= 0:
        return 0.0
    f = c.faces[c.act["face"]]
    if f.sea:
        return 0.0
    rails = getattr(c, "_rule_rails", None)
    if rails is None:
        rails = c._L_own > tr["long_min_haul_m"]
    hp = (p.get("switch", {}) or {}).get("haul_profile") or {}
    prof = hp.get("long" if rails else "short") or {}
    if prof.get("moves") == "c03" and getattr(task, "_face_c03", None) is not None:
        C = task._face_c03                      # same route cost the owner priced
    else:
        C = f.C01 if rails else f.C38
        if not np.isfinite(C):
            C = c._C01 if rails else c._C38
    if C < float(p["cooperation"]["relay_min_flatm"]):
        return 0.0
    pull = float(prof["pull_kg"]) if "pull_kg" in prof \
        else tr["f_person_kgf"] / (tr["mu_long"] if rails else tr["mu_short"])
    si, ei = task.block_slice
    crews = np.ceil(c.masses[si:ei] / pull)
    speed = float(prof.get("speed_ms") or tr["drag_speed_ms"])
    l3g = bool((p.get("switch", {}) or {}).get("l3_load_per_tonne"))
    # OP271-7: the leg's half loads the TASK's own tonnes (a unit task its
    # unit tonnes, SC:466), towers the tower's tonnes with the rubble discount
    tps = c.tonnes_of.get(task.tower)
    if tps is None:
        tps = c.tonnes / c.towers
    stone_t = tps * (1.0 - getattr(c, "_fill_f", 0.0)) \
        if task.tower < c.towers else tps
    t1 = (C * relay / speed / 3600.0 + f.L * relay / tr["return_walk_ms"] / 3600.0)
    if l3g:
        # L3: the transfer splits the loading - the leg's half of the STONE
        # tonnes (OP245 item 6: the rubble share never loads)
        half = 0.0 if "load_ph_per_t" in prof \
            else _load_mh(stone_t, p, half=True)
    else:
        t1 += 0.0 if "load_ph_per_t" in prof else tr["load_unload_h"] / 2.0
        half = 0.0
    leg1 = float((crews * t1).sum()) + half
    # OP245 item 3 (SC:575): the owner's task is the BLENDED haul
    # ((1 - s_t) rule + s_t clearance), so leg 1 blends the same way - the
    # old code priced leg 1 on the full face route and subtracted it from the
    # blended total, over-charging leg 1 on clearance towers. The clearance
    # part runs at the dry pull over the minimum-haul trip relay fraction of
    # it, half the load term when the row is not L3, none when it is
    # (add.8 A: no per-crew load time on the clearance haul; the leg's half
    # convention kept for the non-L3 form)
    s_t = (getattr(c, "_clear_shares", None) or {}).get(task.tower, 0.0)
    if s_t > 0:
        pull_dry = tr["f_person_kgf"] / tr["mu_short"]
        crews_d = np.ceil(c.masses[si:ei] / pull_dry)
        t1d = (tr["min_haul_flatm"] * relay / tr["drag_speed_ms"] / 3600.0
               + tr["min_haul_flatm"] * relay
               / tr["return_walk_ms"] / 3600.0)
        if not l3g:
            t1d += tr["load_unload_h"] / 2.0
        leg1_c = float((crews_d * t1d).sum())
        leg1 = (1.0 - s_t) * leg1 + s_t * leg1_c
    return leg1


def _leg1_walk(ctx: Context, comms, c: Community, task: Task) -> float:
    """F16: the leg-1 helper walks to the HAND-OFF point (the relay fraction along
    the quarry->site straight line, the engine's walk convention), not the quarry."""
    j = task.leg1_helper
    if j < 0:
        return 0.0
    f = c.faces[c.act["face"]]
    if f.sea:
        px, py = f.qx, f.qy
    else:
        relay = float(c.act.get("relay", 0.0))
        sx, sy = ctx.coords[c.idx]
        px = f.qx + (sx - f.qx) * relay
        py = f.qy + (sy - f.qy) * relay
    return (comms[j].builders
            * _helper_walk_h(ctx, ctx.uids[j], ctx.uids[c.idx],
                             float(np.hypot(px - ctx.coords[j][0],
                                            py - ctx.coords[j][1]))))
