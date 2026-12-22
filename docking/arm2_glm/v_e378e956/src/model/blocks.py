"""Block draws, work parties, stage man-hours (parameters_headline.yaml, verbatim rules).

All formulas here read the parameter file; no magic numbers.

Dressing rule (stone/stages section + PARAMETERS.md):
    1 tower            -> no dressing (cyclopean, undressed)
    2 towers           -> Webster dressing, per tower (10,400 ph = 1,300 md x 8 h)
    3+ towers          -> Webster dressing + facade extra, per tower
    multiplied by the stone's hardness in all cases.
"""
from __future__ import annotations

import numpy as np

from . import params as P


def residents_draw(p: dict, rng: np.random.Generator, towers: int) -> float:
    """C2 (addendum 5): residents ~ U[lo, hi] CONTINUOUS - one real draw;
    builders = round(adult_share x residents), at least 1 (PM:24, PM:47)."""
    lo, hi = p["work_party"]["residents_by_towers"][towers - 1]
    return float(rng.uniform(lo, hi))


def builders(p: dict, residents: int) -> int:
    return max(1, int(np.floor(p["work_party"]["adult_share"] * residents + 0.5)))


def draw_blocks(p: dict, rng: np.random.Generator, towers: int, mf: float,
                vol_mult: float = 1.0,
                tonnes_override: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Block masses (kg) for a whole site: lognormal(ln(median*mf), sigma), clipped to
    [min*mf, max*mf], drawn until the cumulative mass reaches tonnes_per_tower * TWR_N * mf
    (crossing block included). vol_mult (10.2 type_cost) scales the target and the
    per-tower share only: the block law itself stays at the site's mass factor.
    tonnes_override (SCENARIOS.md 842 daybased.lit.classes) replaces the per-tower
    tonnage with Webster's class total for the whole site.
    Returns (masses, tower_of) with blocks assigned to towers in draw order (tower 1
    filled to its own target first, then tower 2, ...)."""
    st = p["stone"]
    target_kg = (tonnes_override if tonnes_override is not None
                 else st["tonnes_per_tower"] * towers) * mf * 1000.0 * vol_mult
    median = st["block_median_kg"] * mf
    # PROFILE PATCH (OP070, the lead): chunked vector draws. The Generator fills C-order,
    # so the stream values equal the single-draw loop's; the site stream is not read
    # again after this call (engine_a setup), so the extra chunk draws are harmless.
    lo, hi = st["block_min_kg"] * mf, st["block_max_kg"] * mf
    parts: list[np.ndarray] = []
    total = 0.0
    chunk = int(target_kg / median * 1.2) + 32
    while total < target_kg:
        m = np.clip(rng.lognormal(np.log(median), st["block_sigma"], size=chunk),
                    lo, hi)
        cs = np.cumsum(np.concatenate(([total], m)))[1:]
        k = int(np.searchsorted(cs, target_kg, side="left"))
        if k < len(m):
            parts.append(m[:k + 1]); total = cs[k]; break
        parts.append(m); total = cs[-1]
    masses = np.concatenate(parts) if parts else np.zeros(0)
    cum = np.cumsum(masses)
    per_tower = target_kg / towers
    # block b belongs to tower min(T-1, floor(mass_before_b / per_tower)) (SCENARIOS 3.3);
    # NOTE: the earlier searchsorted + clip version clamped block indices to <= T-1
    # (latent bug, never consumed by the v1 engine; exposed and fixed with engine A v2)
    mass_before = cum - np.asarray(masses)
    tower_of = np.minimum((mass_before // per_tower).astype(np.int64), towers - 1)
    return masses, tower_of


def stage_hours(p: dict, towers: int, hardness: float, on_outcrop: bool,
                is_protonuraghe: bool, builders_n: int,
                masses: np.ndarray | None = None) -> dict:
    """Unhelped man-hours by stage for one site, with within-site learning per tower.

    quarry: joints (site on its outcrop) or scree rate x stone volume x hardness,
            plus split_cost_mh per split of blocks whose crew exceeds the work party.
    dress:  the tiered rule on the module docstring.
    build:  Webster walling half (build x (1 - lift_share)) per tower.
    lift:   per lifted piece: stair (default) or lever (protonuraghe).
    Learning: tower t (0-based) costs (1 - learning_rate)^t on quarry/dress/build.
    """
    st, stages = p["stone"], p["stages"]
    vol = st["tonnes_per_tower"] * 1000.0 / st["webster_density_kg_m3"]  # fixed volume
    rate = stages["learning_rate"] if stages["learning_on"] else 0.0

    # Webster man-day conversion (§17): at the source day lengths (headline), or at
    # hours_per_day when stages.webster_day_fix is false.
    day_h = p["time"]["hours_per_day"]
    dress_day_h = stages["webster_day_hours"]["dress"] if stages.get("webster_day_fix", True) else day_h
    build_day_h = stages["webster_day_hours"]["build"] if stages.get("webster_day_fix", True) else day_h

    # L2 (addendum 4, OP106-gated): bedrock everywhere when the flag is on;
    # default = joints on outcrop, scree off
    if (p.get("switch", {}) or {}).get("l2_bedrock_all"):
        q_rate = stages["quarry_ph_m3_joints_low"]
    else:
        q_rate = stages["quarry_ph_m3_joints_low"] if on_outcrop \
            else stages["quarry_ph_m3_scree"]
    quarry_ph = q_rate * vol * hardness

    dress_ph_tower = 0.0
    if towers >= stages["dress_fine_min_towers"]:
        dress_ph_tower = (stages["webster_md_per_tower_dress"] * dress_day_h
                          + p["derived"]["facade_extra_ph_per_tower"])
    elif towers > stages["dress_none_max_towers"]:
        dress_ph_tower = stages["webster_md_per_tower_dress"] * dress_day_h
    dress_ph_tower *= hardness

    build_ph_tower = (stages["webster_md_per_tower_build"] * build_day_h
                      * (1 - stages["lift_share_of_build"]))

    quarry_total = dress_total = build_total = 0.0
    for t in range(towers):
        disc = (1.0 - rate) ** t
        quarry_total += quarry_ph * disc
        dress_total += dress_ph_tower * disc
        build_total += build_ph_tower * disc

    if masses is None:  # no block draw available: median-mass approximation
        n_blocks = towers * st["tonnes_per_tower"] * 1000.0 / st["block_median_kg"]
    else:
        n_blocks = len(masses)
    per_piece = (p["derived"]["lift_ph_per_piece_lever"] if is_protonuraghe
                 else p["derived"]["lift_ph_per_piece_stair"])
    lift_total = n_blocks * per_piece

    split_mh = 0.0
    if masses is not None:
        tr = p["transport"]
        pull = tr["f_person_kgf"] / tr["mu_short"]
        crew = np.ceil(masses / pull)
        n_splits = np.maximum(0, np.ceil(crew / max(builders_n, 1)).astype(int) - 1)
        split_mh = float(n_splits.sum()) * stages["split_cost_mh"]

    return {"quarry": quarry_total + split_mh, "dress": dress_total,
            "build": build_total, "lift": lift_total}


def trip_land(p: dict, C: float, L: float, use_rails: bool) -> float:
    """Land trip time (h) for one load: drag out + walk back + load/unload."""
    tr = p["transport"]
    trip = (max(C, tr["min_haul_flatm"]) / tr["drag_speed_ms"] / 3600.0
            + max(L, tr["min_haul_flatm"]) / tr["return_walk_ms"] / 3600.0
            + tr["load_unload_h"])
    return trip


def trip_sea(p: dict, C1: float, L1: float, C2: float, L2: float, sea_km: float) -> float:
    """Sea-option trip time (h) per load, sea_trip_formula verbatim:
    (max(C1,100)+max(C2,100))/drag_speed/3600 + (max(L1,100)+max(L2,100))/walk/3600
    + 2 x transfer_h + boat_factor x 2 x sea_km x 1000/(kn x knot_ms)/3600."""
    sea, tr = p["sea"], p["transport"]
    land = ((max(C1, tr["min_haul_flatm"]) + max(C2, tr["min_haul_flatm"]))
            / tr["drag_speed_ms"] / 3600.0
            + (max(L1, tr["min_haul_flatm"]) + max(L2, tr["min_haul_flatm"]))
            / tr["return_walk_ms"] / 3600.0
            + 2 * sea["transfer_h"])
    boat = p["derived"]["boat_factor"] * 2 * sea_km * 1000 / (sea["sea_kn"] * sea["knot_ms"]) / 3600.0
    return land + boat


def transport_hours(p: dict, masses: np.ndarray, C: float, L: float, use_rails: bool,
                    trip_h: float | None = None) -> float:
    """Transport man-hours for one site: per block, crew x trip time.

    When trip_h is given (the reference sea table's mode-selected trip, per crew), it is
    used verbatim (D-026). Otherwise the land trip is computed:
    trip_h = max(C, min_haul)/drag_speed/3600 + max(L, min_haul)/return_walk/3600 + load/unload.
    Crew = ceil(mass / pull); pull = f_person_kgf / mu of the site's pricing (78.95 dry,
    300 rails)."""
    tr = p["transport"]
    mu = tr["mu_long"] if use_rails else tr["mu_short"]
    pull = tr["f_person_kgf"] / mu
    if trip_h is not None and np.isfinite(trip_h):
        trip = float(trip_h)
    else:
        trip = trip_land(p, C, L, use_rails)
    crew = np.ceil(masses / pull)
    return float((crew * trip).sum())
