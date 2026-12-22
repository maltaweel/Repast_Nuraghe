"""Derived quantities, computed from the parameter file (PARAMETERS.md, 'Derived values').

tests/test_model_derived.py checks each against the 'derived' section of the YAML (rel. tol 1e-6).
"""
from __future__ import annotations

import math

import numpy as np


def course_mass_shares(geom):
    """Mass (volume) share of each 0.9 m course of a solid truncated cone; the last course is cut at the top."""
    h = float(geom["tower_height_m"])
    ch = float(geom["course_height_m"])
    R = float(geom["base_diam_m"]) / 2.0
    r = float(geom["top_diam_m"]) / 2.0
    n = math.ceil(h / ch)
    z = np.minimum(np.arange(n + 1) * ch, h)
    rad = R - (R - r) * z / h
    vol = math.pi * (z[1:] - z[:-1]) / 3.0 * (rad[:-1] ** 2 + rad[:-1] * rad[1:] + rad[1:] ** 2)
    return vol / vol.sum()


def outer_cone_face_m2(geom):
    """Lateral (outer) surface of the truncated cone: pi (R + r) s, s = slant height."""
    h = float(geom["tower_height_m"])
    R = float(geom["base_diam_m"]) / 2.0
    r = float(geom["top_diam_m"]) / 2.0
    return math.pi * (R + r) * math.hypot(R - r, h)


def compute(p):
    st, tr, sea, tm = p["stages"], p["transport"], p["sea"], p["time"]
    stone = p["stone"]
    geom = st["geometry"]
    w = course_mass_shares(geom)
    m3 = stone["tonnes_per_tower"] * 1000.0 / stone["webster_density_kg_m3"]
    boat_pull = sea.get("boat_pull_kg_per_person", tr["pull_kg_per_person"])
    wdh = st["webster_day_hours"]
    if st.get("webster_day_fix", True) is False:  # SCENARIOS.md section 17: every Webster man-day at hours_per_day
        wdh = {k: tm["hours_per_day"] for k in wdh}
    d = {
        "pull_kg_per_person_short": tr["f_person_kgf"] / tr["mu_short"],
        "pull_kg_per_person_long": tr["f_person_kgf"] / tr["mu_long"],
        "boat_factor": sea["crew"] * boat_pull / sea["payload_kg"],
        "hoist_ph_per_block_m": st["lever_ph_per_block_course"] / geom["course_height_m"],
        "n_courses": int(math.ceil(geom["tower_height_m"] / geom["course_height_m"])),
        # phase_frac none = unphased start (SCENARIOS.md section 5): no cohorts
        "n_phases": int(round(1.0 / tm["phase_frac"])) if tm["phase_frac"] is not None else None,
        "stone_m3_per_tower": m3,
        "quarry_ph_per_tower_webster": st["webster_md_per_tower_quarry"] * wdh["quarry"],
        "quarry_ph_per_tower_joints_low": st["quarry_ph_m3_joints_low"] * m3,
        "quarry_ph_per_tower_scree": st["quarry_ph_m3_scree"] * m3,
        "dress_ph_per_tower_webster": st["webster_md_per_tower_dress"] * wdh["dress"],
        "facade_extra_ph_per_tower": outer_cone_face_m2(geom) * st["facing_thickness_m"]
        * (st["facade"]["facade_ph_m3_mid"] - st["facade"]["cyclopean_ph_m3_mid"]),
        "build_ph_per_tower": st["webster_md_per_tower_build"] * wdh["build"] * (1.0 - st["lift_share_of_build"]),
        # SCENARIOS.md 3.1 (tower-formula base): Webster's stages at the source day lengths, build = walling + lift
        "tb_quarry_ph": st["webster_md_per_tower_quarry"] * wdh["quarry"],
        "tb_dress_ph": st["webster_md_per_tower_dress"] * wdh["dress"],
        "tb_build_ph": st["webster_md_per_tower_build"] * wdh["build"],
        "lift_ph_per_piece_stair": (1.0 - w[0]) * st["lever_ph_per_block_course"] * st["stair_lever_last_m"]
        / geom["course_height_m"],
        "lift_ph_per_piece_lever": float(np.sum(w * np.arange(len(w)) * st["lever_ph_per_block_course"])),
        "course_mass_shares": w,
        "boat_pull_kg_per_person": boat_pull,
        "skill_exponent": math.log2(p["cooperation"]["b"]),
    }
    return d
