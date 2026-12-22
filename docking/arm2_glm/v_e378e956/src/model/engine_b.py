"""Engine B: the day-based model (SCENARIOS.md 19-20).

One tick = one working day of hours_per_day (8 h). All sites start on day 1 (or phased
cohorts: the next cohort starts the day after the last site of the current cohort
finishes; safety stop 20,000 days x cohorts).

Site stream (default_rng([seed, uid_int])) draws, in order: U ~ U(0.9, 1.1); the blocks;
(patchwork only) one random(); random(B) cooperation vector (drawn even when p is 0/1).

Builders B = int(min(200, max(50, round(round(50 + 25 x (TWR_N-1)) x U)))). Households
are consecutive groups of household_size (5) builders, the last may be smaller; each
household with >= 1 non-cooperator forms one crew of its non-cooperating members;
cooperators pool freely. maxcrew = max(number of cooperators, largest non-cooperating
household); blocks needing more crew are split into the fewest equal pieces that fit,
starting from k = ceil(m/(pull x maxcrew)) and increasing where needed (each cut adds
split_cost_mh to the pool); sea sites also cut so no piece exceeds payload.

Dispatch (B2, SCENARIOS 19.4 verbatim): at each delivery event the earliest-drawn
unbooked piece needing min(capc, maxcrew) or fewer hands books to the first free
crew-bearing household (index order; SC:800-801: only a household with a
non-cooperator forms a crew) with at least that many members, and that household
drags it with ALL its members (SC:807 literal; MH = crew x trip, SC:809, charged
at booking); else to the first c_need free cooperators. Piece trips are constant per
site, so each booking cascade starts and delivers together: the schedule is waves,
wave w busy on site-relative days [w*D+1, (w+1)*D], D = ceil(trip/H). Pool work
(quarry, dress, build, lift) gets every hand not dragging; the pool may not run
ahead of delivery (done <= target x delivered/total); if the pool completes after
the last delivery, the finish time is interpolated. Oxen rows book ox crews (19.6),
not cooperation, and keep the pre-B2 all-hands consume.

Engine freedom (logged, D-034): the reference's intra-day event clock is represented at
day granularity: a trip longer than H occupies its crew across ceil(trip/H) days,
dispatch cascades repeat at delivery events, and the site's finish time is
interpolated within the finishing day; cross-site help walks take no simulated time
(spec).

Inter-site help (daybased.inter_site_help): on finishing, the site's cooperators (and
absorbed helpers) join the nearest started, unfinished site within 10,000 m next morning
(walk at 1.39 m/s, walk MH charged to the target). Non-cooperators never help.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import params as P
from . import blocks as B

WALK_MS = 1.39          # helper walk speed (= transport.return_walk_ms)
HELP_RADIUS_M = 10_000  # inter-site help search radius


@dataclass
class BSite:
    idx: int
    uid: str
    uid_int: int
    towers: int
    type: str
    builders: int
    masses: np.ndarray
    tower_of: np.ndarray
    coop: np.ndarray              # per-builder cooperation flag
    pool_target: float
    haul_c: float = 0.0
    haul_l: float = 0.0
    sea_trip_h: float | None = None
    x: float = 0.0
    y: float = 0.0
    stone_class: str = ""
    delivered_mass: float = 0.0
    total_mass: float = 0.0
    crews: list = field(default_factory=list)      # per-block crew sizes (after splits)
    block_mass: list = field(default_factory=list) # per-piece masses (after splits)
    piece_of_block: list = field(default_factory=list)
    maxcrew: int = 0               # split cap (largest crew any piece may need)
    tp_busy: np.ndarray | None = None   # B2 marker: None = oxen all-hands, [] = dispatch
    start_day: int = 10 ** 9     # sentinel: not started until its cohort fires
    phase: int = 0
    finish_day: int = -1
    finish_frac: float = 0.0       # interpolated fraction within the finish day
    helpers: int = 0
    helper_hours: float = 0.0      # cumulative helpers x H over working days (22)
    pool_parts: dict = field(default_factory=dict)
    pool_done: float = 0.0
    mh_transport: float = 0.0
    mh_idle: float = 0.0
    mh_help_walk: float = 0.0
    n_splits: int = 0
    ox_h: float = 0.0


def split_blocks(site: BSite, p: dict, sea: bool, oxen: bool = False,
                 pull_arg: float | None = None) -> None:
    """SCENARIOS 19.3: split pieces so crews fit maxcrew; each cut + split_cost.
    Oxen: human pull is unlimited (19.6), so no crew-based cuts; sea payload cuts stay.
    Vector piece construction: identical values to the per-piece loop, numpy-built."""
    tr = p["transport"]
    # B1 (E3/SC:857): crews at the row's friction - f_person_kgf / mu (78.95 kg
    # at mu 0.38, 300 at 0.1, 600 at 0.05, 60 at 0.5); the 100 kg
    # pull_kg_per_person only when the row does not set a mu of its own
    mu_row = (p.get("daybased", {}).get("lit", {}) or {}).get("mu")
    # OP271 finding 5 / SC:857+880: realistic rows pass the per-site pull from
    # the row's own friction (78.95 kg kept at mu 0.38, 300 kg beyond 1,000 m
    # at mu 0.1); explicit daybased.lit.mu rows keep theirs, the rest the
    # headline 100 kg
    pull = float(pull_arg) if pull_arg is not None else (
        tr["f_person_kgf"] / float(mu_row) if mu_row is not None
        else tr["pull_kg_per_person"])
    coop_n = int(site.coop.sum())
    hh = int(p.get("daybased", {}).get("household_size", 5))
    hh_crews = []
    for s0 in range(0, site.builders, hh):
        seg = site.coop[s0:s0 + hh]
        non = int((seg == 0).sum())
        if non > 0:
            hh_crews.append(non)
    maxcrew = max([coop_n] + hh_crews) if (coop_n > 0 or hh_crews) else 1
    payload = p["sea"]["payload_kg"] if sea else None
    masses = np.asarray(site.masses, dtype=np.float64)
    crew = np.ceil(masses / pull)
    k = np.ones(len(masses), dtype=np.int64)
    over = (crew > maxcrew) & (not oxen)
    if over.any():
        k[over] = np.ceil(masses[over] / (pull * maxcrew)).astype(np.int64)
        # the while-refinement, per over-crew block only (rare: heavy blocks)
        for i in np.flatnonzero(over):
            m = masses[i]
            kk = int(k[i])
            while math.ceil(m / kk) / pull > maxcrew:
                kk += 1
            k[i] = kk
    if sea and payload:
        k = np.maximum(k, np.ceil(masses / payload).astype(np.int64))
    n_splits = int((k - 1).clip(min=0).sum())
    pm = np.repeat(masses / k, k)
    if oxen:
        crews = np.full(len(pm), 2, dtype=np.int64)
    else:
        crews = np.ceil(pm / pull).astype(np.int64)
    site.block_mass = pm.tolist()
    site.piece_of_block = np.repeat(np.arange(len(masses), dtype=np.int64), k).tolist()
    site.crews = crews.tolist()
    site.n_splits = n_splits
    site.maxcrew = int(maxcrew)


def new_dispatch(site: BSite, p: dict) -> dict:
    """Dispatch state for SC 19.4 (B2, Reading A): the crew-bearing households
    (members, coop members), the free pools, and the pieces in draw order.
    capc counts household MEMBERSHIP (the dragging crew under Reading A), which
    also makes every candidate placeable, so dispatch cannot starve while
    pieces remain."""
    hh = int(p.get("daybased", {}).get("household_size", 5))
    n_hh = (site.builders + hh - 1) // hh
    hhs = []                      # crew-bearing households: (members, coop members)
    for w in range(n_hh):
        seg = site.coop[w * hh:(w + 1) * hh]
        if int((seg == 0).sum()) > 0:
            hhs.append((min(hh, site.builders - w * hh), int(seg.sum())))
    return {"hhs": hhs, "free_hh": [True] * len(hhs),
            "free_coop": int(site.coop.sum()),
            "need": list(site.crews), "booked": [False] * len(site.crews),
            "remaining": len(site.crews),
            "trip_left": 0.0, "drag_crews": 0}


def dispatch_cascade(state: dict, site: BSite, extra_coop: int = 0) -> int:
    """One cascade of SC 19.4's dispatch (SC:802 "repeated at every event",
    steps 1-5): the earliest-drawn unbooked piece needing min(capc, maxcrew)
    or fewer hands books to the first free crew-bearing household with that
    many members (SC:800-801: only a household with a non-cooperator forms a
    crew; SC:807: it drags with ALL its members, its cooperators out of the
    pool while it drags), else to the first c free cooperators (SC 19.4 step
    4). extra_coop: arrived inter-site helpers join as free cooperators
    (SC:818). Every crew booked in the cascade drags the same wave and returns
    at the event (SC:811), so the pools fully restore at the cascade end.
    Plain loops throughout: this ran under the interpreter's genexpr hot path
    and the box's flaky segfaults point at it; the loops also keep the scan
    linear in pieces per wave instead of rescanning the booked set.
    Returns the crew count booked (0 when nothing is bookable)."""
    hhs, free_hh = state["hhs"], state["free_hh"]
    need, booked = state["need"], state["booked"]
    crews = 0
    while True:                          # book while a piece fits
        capc = state["free_coop"] + extra_coop
        for i in range(len(hhs)):
            if free_hh[i] and hhs[i][0] > capc:
                capc = hhs[i][0]
        lim = min(capc, site.maxcrew)
        j = -1
        for q in range(len(need)):
            if not booked[q] and need[q] <= lim:
                j = q
                break
        if j < 0:
            break                        # nothing bookable: cascade ends
        k = -1
        for i in range(len(hhs)):
            if free_hh[i] and hhs[i][0] >= need[j]:
                k = i
                break
        if k >= 0:
            free_hh[k] = False           # SC:807: drags with all its members
            state["free_coop"] -= hhs[k][1]   # its cooperators drag too
            crew = hhs[k][0]
        elif state["free_coop"] + extra_coop >= need[j]:
            state["free_coop"] -= need[j]     # helpers and site coop draw one
            crew = need[j]                    # pool; crews return at the event
        else:
            break                        # unplaceable candidate: dispatch ends
        booked[j] = True
        state["remaining"] -= 1
        crews += crew
    for i in range(len(free_hh)):        # the wave delivers together: crews
        free_hh[i] = True                # free and re-dispatch at the next event
    state["free_coop"] = int(site.coop.sum())
    return crews


def book_dispatch_day(state: dict, site: BSite, extra_coop: int, th: float,
                      H: float) -> float:
    """One site-day of continuous dispatch (OP309 / SC:766+802+811): a
    cascade starts the moment the previous one returns, inside the day or
    across the day boundary, so the booked hours fill the days back-to-back.
    A trip spilling past H carries its leftover into the next day (SC:766,
    state holds it as trip_left / drag_crews), and a crew returning mid-day
    leaves again the same day on the hours that remain - no ceil(th / H)
    grid, no dropped day remainder. Dispatch cascades draw at every return
    (SC:802), so arrived helpers (SC:818) price in per day. MH = crew x
    booked trip hours (SC:809). Returns the day's busy man-hours."""
    mh = 0.0
    day_left = H
    if state["trip_left"] > 0:       # yesterday's trip spills into today
        take = min(state["trip_left"], day_left)
        mh += state["drag_crews"] * take
        state["trip_left"] -= take
        day_left -= take
    while day_left > 0 and state["remaining"] > 0:
        crews = dispatch_cascade(state, site, extra_coop)
        if crews == 0:
            break                    # nothing bookable today: spare hands
        take = min(th, day_left)
        mh += crews * take
        state["trip_left"] = th - take
        state["drag_crews"] = crews
        day_left -= take
    return mh


def finish_mask(t_rem, pool_done, pool_tg, tr_tot):
    """Sites whose transport and pool are complete (OP297 U): the transport
    side tolerates the wave schedule's accumulated float drift, which scales
    with the booked total (a 1.68M man-hour site carried a 2.06e-09 residual
    against the old absolute 1e-9 gate and idled to the 20,000-day stop with
    its transport paid and its pool at target)."""
    return np.flatnonzero((t_rem <= 1e-9 + 1e-12 * tr_tot)
                          & (pool_done >= pool_tg - 1e-6))


def book_transport(site: BSite, p: dict, t_h: float, H: float):
    """B2 / SCENARIOS 19.4 (SC:800-812): the greedy reference schedule, used by
    tests. The day loop dispatches lazily instead (one cascade per delivery
    event, OP271 finding 4), which books the same waves when no helpers arrive.

    Piece trips are constant per site, so every booking of one cascade starts
    together and delivers together: the schedule is waves, wave w busy on
    site-relative days [(w-1)*D+1, w*D], D = ceil(t_h/H) (D-034: a trip
    occupies its crew across ceil(trip/H) days; MH charged crew x trip exactly).

    Returns (mh_total, busy): busy[d-1] is the man-hours the site's crews spend
    dragging on site-relative day d (0 past the span); those hands are absent
    from the pool on those days, every other hand works the pool under the
    SC:812 delivery cap the day loop applies."""
    st = new_dispatch(site, p)
    waves = []
    while st["remaining"]:
        crews = dispatch_cascade(st, site, 0)
        if not crews:
            break                            # safety: conservation keeps every
        waves.append(crews)                  # piece placeable, so never fires
    assert st["remaining"] == 0, (st["remaining"], len(st["need"]))
    full_days = int(t_h // H)
    tail = t_h - full_days * H
    busy = []
    for crews in waves:
        busy.extend([crews * H] * full_days)
        if tail > 0:
            busy.append(crews * tail)
    return float(sum(crews * t_h for crews in waves)), \
        np.asarray(busy, dtype=np.float64)


# OP240-B4 / SCENARIOS.md 842: Webster's class totals (tonnes; quarry/dress/build
# man-days). The TWR_N -> class mapping is FREE (spec): 1 tower / 2-3 / 4+.
WEBSTER_CLASSES = {
    1: (1350.0, 500.0, 1300.0, 700.0),
    2: (3100.0, 1200.0, 3000.0, 1600.0),
    4: (6700.0, 2500.0, 6400.0, 3500.0),
}


def webster_class(towers: int) -> tuple[float, float, float, float]:
    """(tonnes, quarry_md, dress_md, build_md) for the site's tower class."""
    return WEBSTER_CLASSES[1 if towers <= 1 else (2 if towers <= 3 else 4)]


def pool_target_mh(p: dict, towers: int, is_proto: bool, mf: float,
                   hardness: float, quarry_rule: str | None = None,
                   dress_rule: str | None = None, lift_rule: str | None = None,
                   parts_out: dict | None = None,
                   n_pieces: int | None = None) -> float:
    """Pool target (SCENARIOS 19.5). quarry/dress/lift overrides carry the per-site
    rules of the realistic variants (19.6 lit_rules) and complexfar off-outcrop.
    parts_out (when given) receives the stage split before the learning factor.
    n_pieces (OP240-B6 / SC:848-849) prices stair and lever lift off the pieces
    actually drawn after splitting; without it the tonnage/median estimate below
    stands, which only direct calls hit (the engine always passes the count)."""
    db = p.get("daybased", {})
    lit = db.get("lit", {}) or {}
    st, stages = p["stone"], p["stages"]
    dh = stages["webster_day_hours"]
    # OP240-B4 / SC:842: classes replaces the per-tower tonnage and man-days
    # with Webster's class totals, applied once per site, not per tower.
    cl_t = cl_q = cl_d = cl_b = None
    if lit.get("classes"):
        cl_t, cl_q, cl_d, cl_b = webster_class(towers)
        vol = cl_t * 1000.0 / st["webster_density_kg_m3"]
    else:
        vol = st["tonnes_per_tower"] * 1000.0 / st["webster_density_kg_m3"] * towers
    if not lit:
        pool = (stages["webster_md_per_tower_quarry"] * dh["quarry"]
                + stages["webster_md_per_tower_dress"] * dh["dress"]
                + stages["webster_md_per_tower_build"] * dh["build"]) * towers
        if parts_out is not None:
            parts_out.update(
                quarry=stages["webster_md_per_tower_quarry"] * dh["quarry"] * towers,
                dress=stages["webster_md_per_tower_dress"] * dh["dress"] * towers,
                build=stages["webster_md_per_tower_build"] * dh["build"] * towers,
                lift=0.0)
        return pool
    # literature rules
    q_rule = quarry_rule or lit.get("quarry")
    if q_rule == "scree":
        q = stages["quarry_ph_m3_scree"] * vol
    elif q_rule == "joints_low":
        q = stages["quarry_ph_m3_joints_low"] * vol
    elif q_rule == "joints_high":
        q = float(lit.get("joints_high_ph_m3", 17.5)) * vol
    else:
        q = (cl_q * dh["quarry"] if cl_q is not None
             else stages["webster_md_per_tower_quarry"] * dh["quarry"] * towers)
    # OP240-B3 / SC:844: the run list nulls the literal "none" (run_harness
    # parse_scalar), so an explicit daybased.lit.dress=none arrives here as
    # None with the key present. Resolve only then: an absent key keeps the
    # Webster default, an explicit null IS "none" (dress = 0).
    if dress_rule is None:
        dress_rule = lit.get("dress", "webster")
    if dress_rule in ("none", None):
        dr = 0.0
    elif dress_rule == "fine" and towers >= 2:
        dr = (stages["webster_md_per_tower_dress"] * dh["dress"] * towers
              + p["derived"]["facade_extra_ph_per_tower"] * towers)
    else:
        dr = (cl_d * dh["dress"] if cl_d is not None
              else stages["webster_md_per_tower_dress"] * dh["dress"] * towers)
    if lit.get("density"):
        q *= hardness
        dr *= hardness
    b = (cl_b * dh["build"] * 0.5 if cl_b is not None
         else stages["webster_md_per_tower_build"] * dh["build"] * 0.5 * towers)
    lift_rule = lift_rule or lit.get("lift", "webster")
    med_n = ((cl_t if cl_t is not None else towers * st["tonnes_per_tower"])
             * 1000.0 / st["block_median_kg"])
    # OP240-B6 / SC:848-849: the pieces actually drawn after splitting, when
    # the caller has them; the tonnage/median estimate is fallback only.
    n_pieces_eff = n_pieces if n_pieces is not None else med_n
    if lift_rule == "webster":
        lift = (cl_b * dh["build"] * 0.5 if cl_b is not None
                else stages["webster_md_per_tower_build"] * dh["build"] * 0.5 * towers)
    elif lift_rule == "stair":
        lift = n_pieces_eff * p["derived"]["lift_ph_per_piece_stair"] * (1.0 / 0.9) * 0.9
    elif lift_rule == "lever":
        lift = n_pieces_eff * p["derived"]["lift_ph_per_piece_lever"]
    else:   # ramp (14.3 earth cost, straight to 14 m); OP240-B7 / SC:850 and
        # SC:542: one straight ramp PER TOWER
        lift = towers * 0.5 * (14.0 / 0.2) * 14.0 * 3.0 * \
            (4.2 + p.get("ramp", {}).get("earth_density_kg_m3", 1600) / 1000.0
             + p.get("ramp", {}).get("earth_density_kg_m3", 1600) * 0.000444) * 2.0
    if parts_out is not None:
        parts_out.update(quarry=q, dress=dr, build=b, lift=lift)
    pool = q + dr + b + lift
    if lit.get("learning") and towers > 1:
        lfac = float(np.mean([(1 - p["stages"]["learning_rate"]) ** i
                              for i in range(towers)]))
        # SP-22 (addendum k, OP271 item 2): lift is priced at the undiscounted
        # rate everywhere; the learning factor applies to quarrying, dressing
        # and building only, never to lift (SC:851's discount is superseded)
        pool = (q + dr + b) * lfac + lift
        # OP240-B8 / SC:943: the stage columns are reported scaled to the pool,
        # so the writer needs the same factor the non-lift stages applied
        if parts_out is not None:
            parts_out["learning_factor"] = lfac
    return pool


def build_site(p: dict, seed: int, row, haul_c: float, haul_l: float,
               sea_trip_h: float | None, hardness: float,
               quarry_rule: str | None = None, dress_rule: str | None = None,
               lift_rule: str | None = None, pull: float | None = None,
               oxen: bool | None = None) -> BSite:
    rng = np.random.default_rng([seed, int(row.uid_int)])
    T = int(row.towers)
    u = float(rng.uniform(0.9, 1.1))
    builders = int(min(200, max(50, round(round(50 + 25 * (T - 1)) * u))))
    db = p.get("daybased", {})
    lit = db.get("lit", {}) or {}
    mf = P.mass_factor(p, str(row.stone_class)) if lit.get("density") else 1.0
    masses, tower_of = B.draw_blocks(
        p, rng, T, mf,
        tonnes_override=(webster_class(T)[0] if lit.get("classes") else None))
    p_coop = float(db.get("p_coop", 1.0))
    if db.get("site_coop_prob") is not None:
        p_coop = 1.0 if rng.random() < float(db["site_coop_prob"]) else 0.0
    coop = (rng.random(builders) < p_coop).astype(np.int8)
    is_proto = str(row.type).startswith("Nuraghe a corridoio")
    parts: dict = {}
    site = BSite(idx=-1, uid=str(row.uid), uid_int=int(row.uid_int), towers=T,
                 type=str(row.type), builders=builders, masses=masses,
                 tower_of=tower_of, coop=coop,
                 pool_target=pool_target_mh(p, T, is_proto, mf, hardness,
                                            quarry_rule, dress_rule, lift_rule,
                                            parts_out=parts),
                 haul_c=haul_c, haul_l=haul_l, sea_trip_h=sea_trip_h,
                 x=float(row.x), y=float(row.y), stone_class=str(row.stone_class),
                 total_mass=float(masses.sum()))
    site.pool_parts = parts
    # B3 (addendum 6): sea sites split against the payload cut of SC:794
    split_blocks(site, p, sea=sea_trip_h is not None,
                 oxen=bool(lit.get("oxen")) if oxen is None else oxen,
                 pull_arg=pull)
    # OP240-B6 / SC:848-849: stair and lever lift price the pieces actually
    # drawn after splitting. split_blocks populated site.crews (one entry per
    # post-split piece), so reprice the pool with that count before the split
    # cuts and the sea hoist are added.
    if (lift_rule or lit.get("lift", "webster")) in ("stair", "lever"):
        parts = {}
        site.pool_target = pool_target_mh(p, T, is_proto, mf, hardness,
                                          quarry_rule, dress_rule, lift_rule,
                                          parts_out=parts,
                                          n_pieces=len(site.crews))
        site.pool_parts = parts
    site.pool_target += site.n_splits * p["stages"]["split_cost_mh"]
    if sea_trip_h is not None:   # sea hoist: (0.37/0.9) x hoist height per piece (19.6)
        # B3: the frame column is hoist_a_m (was read as hoist_m, always absent)
        hoist = float(row["hoist_a_m"]) if "hoist_a_m" in row.index and np.isfinite(
            row.get("hoist_a_m", np.nan)) else 0.0
        site.pool_target += (0.37 / 0.9) * hoist * len(site.masses)
    return site


def trip_h(p: dict, site: BSite) -> float:
    """SCENARIOS 19.6 trip per crew."""
    tr = p["transport"]
    if site.sea_trip_h is not None:
        return float(site.sea_trip_h)
    return (max(site.haul_c, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
            + max(site.haul_l, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
            + tr["load_unload_h"])


def trip_ox(p: dict, site: BSite) -> float:
    """Ox trip (19.6): 0.75 m/s out and back; same distance basis as the human trip
    (flat-m loaded leg, real-m return, load/unload). FREE: distance basis mirrors 19.6
    human trip; the speed is the spec's. Sea sites keep the boat trip."""
    tr = p["transport"]
    if site.sea_trip_h is not None:
        return float(site.sea_trip_h)
    ox_ms = float(p.get("daybased", {}).get("lit", {}).get("ox_speed_ms", 0.75))
    return (max(site.haul_c, tr["min_haul_flatm"]) / ox_ms / 3600.0
            + max(site.haul_l, tr["min_haul_flatm"]) / ox_ms / 3600.0
            + tr["load_unload_h"])


def ox_crews(site: BSite, p: dict):
    """daybased.lit.oxen: yokes per block; returns (n_yokes_list, ox_hours_factor)."""
    eff = [0.95, 0.80, 0.63]
    yokes = []
    for m in site.block_mass:
        y = 1
        while y <= 3 and y * 2 * 515.0 * eff[y - 1] < m * 9.81 * 0.3:
            y += 1
        yokes.append(min(y, 3))
    return yokes


def simulate_island(p: dict, seed: int, frame, haul_C, haul_L, trip_sea,
                    rules=None, verbose=False, pull=None, oxen_sites=None):
    """One seed over the island (day-granular accounting, D-034).

    Per site: transport hand-hours T_rem = sum(crew x trip) over the split pieces; each
    day the site's hand-hours ((builders + helpers) x H) go to transport first (min with
    T_rem), the rest to the pool, capped by the delivered mass share. Finish = the day
    transport completes AND the pool reaches its (delivered-capped) target, interpolated
    within the day. Inter-site help arrivals join the morning after the donor finishes.
    """
    H = float(p["time"]["hours_per_day"])
    db = p.get("daybased", {})
    oxen = bool((db.get("lit", {}) or {}).get("oxen"))
    phased = p["time"]["phase_frac"] is not None
    order = np.random.default_rng([seed, p["time"]["phase_stream"]]).permutation(len(frame))
    k = max(1, int(round(1.0 / p["time"]["phase_frac"]))) if phased else 1
    cohorts = [order[int(np.floor(j * len(frame) / k)):
                     int(np.floor((j + 1) * len(frame) / k))] for j in range(k)]
    sites: list[BSite] = []
    tr_total = {}
    idx_of = {}
    for i in order:
        row = frame.iloc[int(i)]
        # OP240-B5 / SC:880-884: rules (quarry/dress/lift per site) arrive from
        # the runner when the row sets daybased.lit_rules=realistic*
        qr = dr = lr = None
        if rules is not None:
            qr, dr, lr = str(rules[0][int(i)]), str(rules[1][int(i)]), str(rules[2][int(i)])
        # OP297 X / SC:880-881: oxen only on routes over 1 km, per site
        oxen_i = None if oxen_sites is None else bool(oxen_sites[int(i)])
        s = build_site(p, seed, row, float(haul_C[int(i)]), float(haul_L[int(i)]),
                       (None if not np.isfinite(trip_sea[int(i)])
                        else float(trip_sea[int(i)])),
                       P.hardness(p, str(row.stone_class)),
                       quarry_rule=qr, dress_rule=dr, lift_rule=lr,
                       pull=(None if pull is None else float(pull[int(i)])),
                       oxen=oxen_i)
        s.idx = int(i)
        # OP070-B memory: the piece lists exist only for the transport total, so it
        # books HERE, per site, and the lists free at once - the peak was every
        # site's pieces coexisting before the totals ran
        oxen_i = oxen if oxen_sites is None else bool(oxen_sites[int(i)])
        yokes = ox_crews(s, p) if oxen_i else None
        if oxen_i:
            t_ox = trip_ox(p, s)
            # 2 men draw each piece (labour); ox hours reported separately, not labour
            tr_total[s.idx] = 2.0 * t_ox * len(s.crews)
            s.ox_h = sum(2 * y * t_ox for y in yokes)
            s.tp_busy = None              # oxen keep the D-034 all-hands consume
        else:
            # B2 / SC:800-812: dispatch books lazily, one cascade per delivery
            # event (SC:802 "repeated at every event"; OP271 finding 4), so
            # arrived helpers join the pool (SC:818). A booking household drags
            # with all its members (SC:807), MH = crew x trip (SC:809), charged
            # as the wave schedule accrues.
            t_h = trip_h(p, s)
            s.tp_state = new_dispatch(s, p)
            s.tp_busy = []
            s.tp_th = t_h
            tr_total[s.idx] = float(sum(c * t_h for c in s.crews))
        s._t_rem = tr_total[s.idx]
        s.crews = []
        s.block_mass = []
        s.piece_of_block = []
        sites.append(s)
        idx_of[int(i)] = s
    help_on = bool(db.get("inter_site_help"))
    if not phased:   # unphased: every site starts day 1 (19.1)
        for s in sites:
            s.start_day = 1
    max_days = 20_000 * k
    day = 0
    finished = 0
    n = len(sites)
    cohort_i = 0
    arrivals: list[tuple[int, int, float]] = []   # (effective_day, target idx, donors)
    # ---- vector day loop (OP070-B): identical per-site arithmetic, numpy over sites.
    # Elementwise float ops match the scalar loop bit for bit; the help/cohort
    # bookkeeping stays sequential in the original site order.
    t_rem = np.array([s._t_rem for s in sites], dtype=np.float64)
    tr_tot = np.array([tr_total[s.idx] for s in sites], dtype=np.float64)
    pool_tg = np.array([s.pool_target for s in sites], dtype=np.float64)
    tot_mass = np.array([s.total_mass for s in sites], dtype=np.float64)
    builders_i = np.array([s.builders for s in sites], dtype=np.int64)
    helpers = np.zeros(n, dtype=np.int64)
    pool_done = np.zeros(n, dtype=np.float64)
    mh_transport = np.zeros(n, dtype=np.float64)
    mh_idle = np.zeros(n, dtype=np.float64)
    helper_hours = np.zeros(n, dtype=np.float64)
    mh_help_walk = np.zeros(n, dtype=np.float64)
    start_day = np.full(n, 10 ** 9, dtype=np.int64)
    finish_day = np.full(n, -1, dtype=np.int64)
    for si, s in enumerate(sites):
        if s.start_day < 10 ** 9:
            start_day[si] = s.start_day
    xs = np.array([s.x for s in sites], dtype=np.float64)
    ys = np.array([s.y for s in sites], dtype=np.float64)
    coop_n = np.array([int(s.coop.sum()) for s in sites], dtype=np.int64)
    list_idx = {}                     # site-list position of each frame idx
    for si, s in enumerate(sites):
        list_idx[s.idx] = si
    while finished < n and day < max_days:
        day += 1
        if phased and cohort_i < k:
            prev = cohorts[cohort_i - 1] if cohort_i else []
            if cohort_i == 0 or all(finish_day[list_idx[int(j)]] > 0 for j in prev):
                for j in cohorts[cohort_i]:
                    si = list_idx[int(j)]
                    start_day[si] = day
                    sites[si].phase = cohort_i
                cohort_i += 1
        for (eff_day, ti, donors) in [a for a in arrivals if a[0] == day]:
            helpers[list_idx[ti]] += donors
        arrivals = [a for a in arrivals if a[0] > day]
        act = np.flatnonzero((start_day <= day) & (finish_day < 0))
        if len(act) == 0:
            continue
        hands = (builders_i[act] + helpers[act]) * H
        helper_hours[act] += np.where(helpers[act] > 0, helpers[act] * H, 0.0)
        # B2: the crews the dispatch booked drag the transport (busy man-hours
        # from the wave schedule); every hand not dragging works the pool under
        # the SC:812 delivery cap. Oxen rows keep the D-034 all-hands consume.
        busy = np.zeros(len(act), dtype=np.float64)
        for gi in np.flatnonzero(t_rem[act] > 1e-12):
            si = int(act[gi])
            sched = sites[si].tp_busy
            if sched is None:
                busy[gi] = min(t_rem[si], hands[gi])
                continue
            st = sites[si].tp_state
            # SC:802 dispatch repeats at every event: a cascade fires as soon
            # as the previous one returns, the same day when hours remain
            # (OP309: no ceil(trip/H) grid wait, no dropped day remainder;
            # SC:946 island days count from start_day, the start day is site
            # day 1, OP271 finding 3); arrived helpers join as free
            # cooperators (SC:818, OP271 finding 4)
            mh = (book_dispatch_day(st, sites[si],
                                    int(helpers[si]) if help_on else 0,
                                    sites[si].tp_th, H)
                  if (st["remaining"] or st["trip_left"] > 0) else 0.0)
            busy[gi] = mh if mh <= t_rem[si] else t_rem[si]
        t_done = busy
        t_rem[act] -= t_done
        delivered_share = 1.0 - t_rem[act] / np.maximum(tr_tot[act], 1e-9)
        cap = pool_tg[act] * np.minimum(1.0, delivered_share)
        pool_add = np.minimum(hands - t_done,
                              np.maximum(0.0, cap - pool_done[act]))
        pool_done[act] += pool_add
        mh_transport[act] += t_done
        mh_idle[act] += np.maximum(0.0, hands - t_done - pool_add)
        fin = finish_mask(t_rem[act], pool_done[act], pool_tg[act],
                          tr_tot[act])
        for fi in fin:                # ascending site-list order, like the scalar loop
            si = int(act[fi])
            s = sites[si]
            s.finish_day = day
            finish_day[si] = day
            # 19.4: interpolated within the finishing day (transport + pool share
            # of that day's hands); day-granular otherwise (D-034)
            hd = float(hands[fi])
            s.finish_frac = min(1.0, (float(t_done[fi]) + float(pool_add[fi])) / hd) \
                if hd > 0 else 1.0
            finished += 1
            if help_on:
                donors = coop_n[si] + int(helpers[si])
                if donors > 0:
                    best, bd = -1, HELP_RADIUS_M
                    for oi in range(n):
                        if oi == si or start_day[oi] > day or finish_day[oi] > 0:
                            continue
                        d = float(np.hypot(xs[si] - xs[oi], ys[si] - ys[oi]))
                        if d < bd:
                            best, bd = oi, d
                    if best >= 0:
                        mh_help_walk[best] += donors * bd / WALK_MS / 3600.0
                        arrivals.append((day + 1, sites[best].idx, donors))
    for si, s in enumerate(sites):
        s.start_day = int(start_day[si])
        s.finish_day = int(finish_day[si])
        s.helpers = int(helpers[si])
        s.helper_hours = float(helper_hours[si])
        s.pool_done = float(pool_done[si])
        s.mh_transport = float(mh_transport[si])
        s.mh_idle = float(mh_idle[si])
        s.mh_help_walk = float(mh_help_walk[si])
    return sites
