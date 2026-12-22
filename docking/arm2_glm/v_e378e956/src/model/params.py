"""Canonical parameter loading (data/inputs/params/parameters_headline.yaml).

This module ONLY reads the shared parameter file and exposes it plus the file's own
derived values. It never overrides a value: parameters_headline.yaml is the single
source of truth (D-019/D-020). RNG streams follow the file's seeds section exactly:
    per-site:   default_rng([seed, uid_int])            residents draw, then blocks
    decisions:  default_rng([seed, uid_int, 7])         requests, learning, imitation
    island:     default_rng([seed, 99991])              start order, defectors
    cohorts:    default_rng([seed, 4242])               cohort permutation
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[2]
PARAMS = (ROOT / "../data/inputs/params/parameters_headline.yaml").resolve()


def load() -> dict:
    with open(PARAMS) as f:
        p = yaml.safe_load(f)
    check_derived(p)
    return p


def check_derived(p: dict) -> None:
    """The 'derived' block in the file is a check: recompute and assert closeness."""
    d = p["derived"]
    st, tr, stages = p["stone"], p["transport"], p["stages"]
    checks = {
        "pull_kg_per_person_short": tr["f_person_kgf"] / tr["mu_short"],
        "pull_kg_per_person_long": tr["f_person_kgf"] / tr["mu_long"],
        "boat_factor": p["sea"]["crew"] * p["sea"]["boat_pull_kg_per_person"] / p["sea"]["payload_kg"],
        "hoist_ph_per_block_m": stages["lever_ph_per_block_course"] / stages["geometry"]["course_height_m"],
        "n_courses": int(np.ceil(stages["geometry"]["tower_height_m"] / stages["geometry"]["course_height_m"])),
        "stone_m3_per_tower": st["tonnes_per_tower"] * 1000 / st["webster_density_kg_m3"],
        "quarry_ph_per_tower_joints_low": stages["quarry_ph_m3_joints_low"] * st["tonnes_per_tower"] * 1000 / st["webster_density_kg_m3"],
        "quarry_ph_per_tower_scree": stages["quarry_ph_m3_scree"] * st["tonnes_per_tower"] * 1000 / st["webster_density_kg_m3"],
        "dress_ph_per_tower_webster": stages["webster_md_per_tower_dress"] * stages["webster_day_hours"]["dress"],
        "build_ph_per_tower": stages["webster_md_per_tower_build"] * stages["webster_day_hours"]["build"] * (1 - stages["lift_share_of_build"]),
    }
    for k, v in checks.items():
        assert abs(d[k] - v) < 1e-6 * max(1.0, abs(v)), f"derived check failed: {k}: {d[k]} vs {v}"


def mass_factor(p: dict, stone_class: str) -> float:
    """mf: density mass factor (block volume fixed, mass scales)."""
    return p["stone"]["density_kg_m3"].get(stone_class, p["stone"]["webster_density_kg_m3"]) / p["stone"]["webster_density_kg_m3"]


def hardness(p: dict, stone_class: str) -> float:
    return p["stone"]["hardness"].get(stone_class, 1.0)


def seed_rngs(seed: int, uid_int: int):
    """The file's RNG streams for one (seed, site)."""
    return {
        "site": np.random.default_rng([seed, uid_int]),
        "decision": np.random.default_rng([seed, uid_int, 7]),
        "island": np.random.default_rng([seed, 99991]),
        "cohort": np.random.default_rng([seed, 4242]),
    }


def seeds(p: dict) -> list[int]:
    lo, hi = p["seeds"]["seeds"]
    return list(range(lo, hi + 1))


def _cone_course_shares(r_base: float, r_top: float, height: float, n_courses: int) -> np.ndarray:
    """Truncated-cone course mass shares: n equal-height slices, slice volume by the
    cone-frustum formula. The agent's discretisation (the file's own course shares are
    not recoverable from its prose; D-030): used ONLY when geometry/lever are overridden,
    the file's derived lift constants are canonical otherwise."""
    ks = np.arange(n_courses + 1)
    radii = r_top + (r_base - r_top) * (1.0 - ks / n_courses)  # k=0 at the base
    h_c = height / n_courses
    v = np.pi * h_c * (radii[:-1] ** 2 + radii[:-1] * radii[1:] + radii[1:] ** 2) / 3.0
    return v / v.sum()


def recompute_derived(p: dict, changed: set[str] | None = None) -> None:
    """Recompute the file's derived block from the (possibly overridden) sections.

    The file's own derived block is the CHECK for the unresolved file (check_derived in
    load()) and stays CANONICAL wherever its inputs were not overridden: the reference
    discretisation of the course-mass shares is not recoverable from the file's prose, so
    the lift constants are only recomputed when geometry or the lever rate is overridden
    (D-030). `changed` = the set of overridden dotted keys (run_harness)."""
    changed = changed or set()
    d, st, tr, stages, sea, g = (p["derived"], p["stone"], p["transport"],
                                 p["stages"], p["sea"], p["stages"]["geometry"])
    d["pull_kg_per_person_short"] = tr["f_person_kgf"] / tr["mu_short"]
    d["pull_kg_per_person_long"] = tr["f_person_kgf"] / tr["mu_long"]
    d["boat_factor"] = sea["crew"] * sea["boat_pull_kg_per_person"] / sea["payload_kg"]
    d["stone_m3_per_tower"] = st["tonnes_per_tower"] * 1000 / st["webster_density_kg_m3"]
    d["quarry_ph_per_tower_joints_low"] = stages["quarry_ph_m3_joints_low"] * d["stone_m3_per_tower"]
    d["quarry_ph_per_tower_scree"] = stages["quarry_ph_m3_scree"] * d["stone_m3_per_tower"]
    d["dress_ph_per_tower_webster"] = stages["webster_md_per_tower_dress"] * stages["webster_day_hours"]["dress"]
    d["build_ph_per_tower"] = stages["webster_md_per_tower_build"] * stages["webster_day_hours"]["build"] * (1 - stages["lift_share_of_build"])
    geom_keys = {"stages.geometry.base_diam_m", "stages.geometry.top_diam_m",
                 "stages.geometry.tower_height_m", "stages.geometry.course_height_m"}
    if changed & geom_keys:
        n_courses = int(np.ceil(g["tower_height_m"] / g["course_height_m"]))
        d["n_courses"] = n_courses
        rb, rt, h = g["base_diam_m"] / 2, g["top_diam_m"] / 2, g["tower_height_m"]
        slant = float(np.sqrt((rb - rt) ** 2 + h ** 2))
        face_m2 = np.pi * (rb + rt) * slant
        d["facade_extra_ph_per_tower"] = (face_m2 * stages["facing_thickness_m"]
                                          * (stages["facade"]["facade_ph_m3_mid"]
                                             - stages["facade"]["cyclopean_ph_m3_mid"]))
    if (changed & geom_keys) or "stages.lever_ph_per_block_course" in changed:
        d["hoist_ph_per_block_m"] = stages["lever_ph_per_block_course"] / g["course_height_m"]
        w = _cone_course_shares(g["base_diam_m"] / 2, g["top_diam_m"] / 2,
                                g["tower_height_m"], d["n_courses"])
        lever = stages["lever_ph_per_block_course"]
        d["lift_ph_per_piece_stair"] = float((1 - w[0]) * lever * stages["stair_lever_last_m"] / g["course_height_m"])
        d["lift_ph_per_piece_lever"] = float((w * np.arange(len(w))).sum() * lever)
    # time section consistency (unphased runs have no cohorts: n_phases stays as set)
    frac = p["time"]["phase_frac"]
    if frac:
        p["time"]["n_phases"] = max(1, int(round(1.0 / frac)))


def finalize(p: dict, changed: set[str] | None = None) -> dict:
    """Apply run-list overrides then recompute derived values (run-cell path)."""
    recompute_derived(p, changed)
    return p
