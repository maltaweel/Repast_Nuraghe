"""Headline simulation: P10 cohorts, 90-day seasons, cooperation per the canonical spec.

State per active site (numpy arrays over the cohort): remaining MH per stage
(quarry, dress, transport, build, lift), builders, residents, backlog_days.
Stages run in chaîne order per tower; at this granularity the site works through its
remaining pool with daily capacity builders x hours_per_day; a season = season_days days.

Cooperation (cooperation section, verbatim):
- requests: a community behind plan asks the nearest candidates within R_m on the stage
  with the largest remaining share (quarry, dress, transport relay leg 1, build).
- acceptance: logit beta0 + beta1 trust - beta2 backlog_days - beta3 distance_km,
  Bernoulli draw from the decision stream; max_asks candidates per task.
- help_mode join: the helper adds join_hands_per_block[stage] hands for the season
  (transport: each block's own crew stays; helpers only take relay leg 1).
- trust: +delta_up when the asked community helps; -delta_down when it refuses after
  having received help from the asker; alliance at mutual trust >= alliance_threshold.
- imitation: p_imit per tower of copying a cheaper neighbour's strategy.
- defector_frac 0.0 in the headline; tracks off; shared quarry off.

Relay (transport.relay_*): legs split at relay_fractions of the route's mu 0.3 cost;
leg 1 by the helper (pays half load/unload, no minimum), leg 2 by the owner.
relay_min_flatm: no relay on routes cheaper than 300 flatm.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import params as P
from . import blocks as B


STAGES = ("quarry", "dress", "transport", "build", "lift")


@dataclass
class SiteState:
    idx: int                      # position in the site frame
    uid: str
    towers: int
    residents: int
    builders: int
    masses: np.ndarray
    tower_of: np.ndarray
    demand: dict                  # stage -> total MH (unhelped baseline, learning applied)
    remaining: dict = field(default_factory=dict)
    seasons_worked: int = 0
    done_season: int | None = None
    trust: dict = field(default_factory=dict)      # dyad idx -> trust, init trust0
    helped_received: set = field(default_factory=set)  # dyads that helped us (for delta_down)
    alliances: set = field(default_factory=set)     # mutual trust >= alliance_threshold


def prepare_site(p: dict, seed: int, row, on_outcrop: bool, haul_C: float,
                 haul_L: float, use_rails: bool, trip_h: float | None = None) -> SiteState:
    rngs = P.seed_rngs(seed, int(row.uid_int))
    site_rng = rngs["site"]
    residents = B.residents_draw(p, site_rng, int(row.towers))
    builders_n = B.builders(p, residents)
    mf = P.mass_factor(p, row.stone_class)
    hard = P.hardness(p, row.stone_class)
    masses, tower_of = B.draw_blocks(p, site_rng, int(row.towers), mf)
    st = B.stage_hours(p, int(row.towers), hard, on_outcrop,
                       str(row.type).startswith("Nuraghe a corridoio"), builders_n, masses)
    # transport: per-block crews x the site's trip time (reference sea table, D-026)
    transport_mh = B.transport_hours(p, masses, haul_C, haul_L, use_rails, trip_h)
    demand = {"quarry": st["quarry"], "dress": st["dress"], "transport": transport_mh,
              "build": st["build"], "lift": st["lift"]}
    ss = SiteState(idx=int(row.Index) if hasattr(row, "Index") else -1,
                   uid=row.uid, towers=int(row.towers), residents=residents,
                   builders=builders_n, masses=masses, tower_of=tower_of,
                   demand=demand)
    ss.remaining = dict(demand)
    return ss


def site_total_mh(ss: SiteState) -> float:
    return sum(ss.demand.values())


def simulate_island(p: dict, seed: int, frame, on_outcrop, haul_C, haul_L, use_rails,
                    coords_xy, verbose=False) -> dict:
    """coords_xy: (N, 2) metric coordinates (EPSG:25832 metres) of the sites."""
    """One seed over the whole island. Returns island totals and per-site completion.

    frame: the site frame (see sites.load_sites), len N, in shared file order.
    """
    n = len(frame)
    rng_cohort = np.random.default_rng([seed, p["time"]["phase_stream"]])
    order = rng_cohort.permutation(n)
    n_phases = p["time"]["n_phases"]
    cohort_size = int(np.ceil(n * p["time"]["phase_frac"]))

    # per-site static prepared once (RNG streams per seed)
    sea_off = p["sea"].get("sea_kn") is None  # sea.sea_kn=none: land trips only (§17)
    sites: list[SiteState] = []
    for i in range(n):
        th = frame.iloc[i].get("trip_h", np.nan)
        ss = prepare_site(p, seed, frame.iloc[i], bool(on_outcrop[i]),
                          float(haul_C[i]), float(haul_L[i]), bool(use_rails[i]),
                          float(th) if (np.isfinite(th) and not sea_off) else None)
        sites.append(ss)

    # neighbourhoods for cooperation: within R_m straight line (precomputed once)
    from scipy.spatial import cKDTree
    tree = cKDTree(coords_xy)
    R = p["cooperation"]["R_m"]
    neighbours = tree.query_ball_point(coords_xy, R)

    season_days = p["time"]["season_days"]
    hours_day = p["time"]["hours_per_day"]
    max_seasons = p["time"]["max_seasons"]

    done_season = np.full(n, -1, dtype=np.int64)
    mh_by_stage = {s: 0.0 for s in STAGES}
    total_seasons = 0
    cohort_start = 0
    all_done = False
    while cohort_start < n_phases and not all_done:
        lo = cohort_start * cohort_size
        hi = min(n, lo + cohort_size) if cohort_start == n_phases - 1 else (cohort_start + 1) * cohort_size
        members = order[lo:hi]
        active = [sites[i] for i in members]
        for s_ in active:
            s_.trust = {ci: p["cooperation"]["trust0"] for ci in neighbours[s_.idx]}
        # population ceiling on the cohort (work_party.population_ceiling; none = no ceiling)
        ceiling = p["work_party"].get("population_ceiling")
        if ceiling is not None:
            residents_sum = sum(s.residents for s in active)
            assert residents_sum <= ceiling, \
                f"cohort exceeds island ceiling ({residents_sum})"
        finished = np.zeros(len(active), dtype=bool)
        season = 0
        while not finished.all() and season < max_seasons:
            season += 1
            # per-site daily capacity for the season
            for j, s in enumerate(active):
                if finished[j]:
                    continue
                cap = s.builders * hours_day * season_days
                # cooperation: ask neighbours for the largest remaining stage
                coop_hands = {st_: 0.0 for st_ in STAGES}
                rng_dec = np.random.default_rng([seed, int(frame.iloc[s.idx].uid_int), 7])
                active_pos = [t.idx for t in active]
                _cooperation_round(p, s, sites, active_pos, coords_xy, rng_dec, coop_hands)
                for st_ in STAGES:
                    hands = s.builders + coop_hands.get(st_, 0.0)
                    work = hands * hours_day * season_days
                    used = min(s.remaining[st_], work)
                    s.remaining[st_] -= used
                    mh_by_stage[st_] += used
                if all(v <= 1e-9 for v in s.remaining.values()):
                    finished[j] = True
                    s.done_season = total_seasons + season
                    done_season[s.idx if s.idx >= 0 else members[j]] = s.done_season
        total_seasons += season
        cohort_start += 1
    all_done = True
    return {
        "seed": seed,
        "total_seasons": total_seasons,
        "done_season": done_season,
        "mh_by_stage": mh_by_stage,
        "total_mh": sum(mh_by_stage.values()),
        "island_man_days": sum(mh_by_stage.values()) / p["time"]["hours_per_day"],
        "sites": sites,
    }


def _cooperation_round(p: dict, s: SiteState, sites, active_pos, coords_xy,
                       rng_dec: np.random.Generator, coop_hands: dict) -> None:
    """One season's help requests for site s: join mode, trust-logit acceptance,
    dyad trust updates and alliance formation (cooperation section, verbatim).
    Helpers are ACTIVE cohort communities only (D-024), asked in ascending distance
    order, matching the MPI engine (identity test, tests/test_identity.py)."""
    co = p["cooperation"]
    if not co["requests"] or len(active_pos) == 0:
        return
    shares = {st_: (s.remaining[st_] / max(s.demand[st_], 1e-9)) for st_ in STAGES
              if s.demand[st_] > 0}
    if not shares:
        return
    stage = max(shares, key=shares.get)
    if s.remaining[stage] <= 1e-9:
        return
    R = co["R_m"]
    candidates = sorted(
        (ci for ci in active_pos if ci != s.idx
         and float(np.hypot(*(coords_xy[s.idx]
                              - coords_xy[ci]))) <= R),
        key=lambda ci: float(np.hypot(*(coords_xy[s.idx]
                                        - coords_xy[ci]))))
    asks = 0
    backlog_days = sum(s.remaining.values()) / max(
        s.builders * p["time"]["hours_per_day"], 1e-9)
    for ci in candidates:
        if asks >= co["max_asks"]:
            break
        helper = sites[ci]
        if stage != "transport" and sum(helper.remaining.values()) <= 1e-9:
            continue  # finished communities do not help (relay legs may still)
        d_km = float(np.hypot(*(coords_xy[s.idx] - coords_xy[ci]))) / 1000.0
        trust = s.trust.get(ci, co["trust0"])
        z = (co["beta0"] + co["beta1"] * trust - co["beta2"] * backlog_days
             - co["beta3"] * d_km)
        p_accept = 1.0 / (1.0 + np.exp(-z))
        asks += 1
        if rng_dec.random() < p_accept:
            hands = co["join_hands_per_block"].get(stage, 2)
            coop_hands[stage] += hands
            s.trust[ci] = min(1.0, trust + co["delta_up"])
            s.helped_received.add(ci)
            if s.trust[ci] >= co["alliance_threshold"]:
                s.alliances.add(ci)
        elif ci in s.helped_received:
            s.trust[ci] = max(0.0, s.trust.get(ci, co["trust0"]) - co["delta_down"])
