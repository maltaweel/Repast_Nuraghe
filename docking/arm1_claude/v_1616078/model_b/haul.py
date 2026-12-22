"""Per-site static inputs of engine B (seed independent): haul row, trip per crew, pull, mass factor, hardness,
sea mode, Webster / literature stage terms that do not depend on the pieces (SCENARIOS.md 19.5, 19.6).

Haul rows (B07, B09, B10, B26; docs/MODEL_CHOICES_B.md):
  base       data/processed/site_haul.csv (haul_raw_flatm = the unfloored cost, source_class, flag, path_len_m;
             D057: not haul_flatm, which is floored at 100)
  mu0.38 / mu0.1 / mu0.05 / mu0.5 / buildstone_mu0.1: data/processed/engineb/haul_lcp_*.csv, a least-cost search
             on each raster (D056, audit OP085 B1; supersedes the B08 re-pricing)
  buildstone / complexfar: data/processed/engineb/haul_<table>.csv (mu 0.3; model_b/prep_haul.py)
Every row carries its own class and on-outcrop flag; quarry joints/scree and density follow the chosen row (19.6).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .params import add4_on, load_ph_per_t, sha256_file

ROOT = Path(__file__).resolve().parents[1]
ENGB = ROOT / "data/processed/add2/engineb"  # D058: clean set (gated ADD-2 tables; no legacy B08 tables here)
PROC = ROOT / "data/processed/add2"  # D058: the gated floor-15 route tables (release_* keep data/processed/)
TABLE_FILES = {"mu0.38": "lcp_mu038", "mu0.1": "lcp_mu01", "mu0.05": "lcp_mu005", "mu0.5": "lcp_mu05",
               "buildstone": "buildstone", "buildstone_mu0.1": "lcp_buildstone_mu01", "complexfar": "complexfar"}
PROTO = "Nuraghe a corridoio (protonuraghe)"


def base_rows():
    h = pd.read_csv(PROC / "site_haul.csv").set_index("UID")
    f = pd.read_parquet(PROC / "site_faces.parquet")
    f0 = f[f["face_rank"] == 0].set_index("UID").reindex(h.index)
    if f0["L_m"].isna().any():
        raise ValueError("face table lacks a rank-0 face for some site")
    flag = h["flag"].astype(str)
    ovr = flag.str.contains("override")
    # base route length: site_haul.csv path_len_m; the D024 override sites sit on their outcrop (length 0) (B07)
    L = h["path_len_m"].fillna(0.0).astype(float).where(~ovr, 0.0)
    return pd.DataFrame({"C03": raw_cost(h), "L": L,
                         "C038": f0["C038"].astype(float), "C01": f0["C01"].astype(float),
                         "L_face": f0["L_m"].astype(float), "cls": h["source_class"].astype(str),
                         "on_outcrop": flag.str.startswith("on_own_outcrop")}, index=h.index)


def raw_cost(h):
    """Unfloored mu 0.3 route cost of site_haul.csv (D057, ADD-2). Its `haul_flatm` is already floored at the
    minimum haul it was built with (compute_haul.py: max(d, min_haul); the current file was built before ADD-2;
    on-outcrop, unreachable and local-quarry sites are set to the floor), so engine B reads `haul_raw_flatm` and applies the resolved transport.min_haul_flatm in the
    trip. D024 override sites are on their outcrop (0); sites without a reachable outcrop (raw NaN: unreachable /
    local_quarry_assumed) take 0, i.e. the local quarry at the minimum haul (headline unreachable_policy)."""
    flag = h["flag"].astype(str)
    return h["haul_raw_flatm"].astype(float).fillna(0.0).where(~flag.str.contains("override"), 0.0)


def table_rows(name):
    path = ENGB / f"haul_{TABLE_FILES[name]}.csv"
    if not path.exists():
        raise FileNotFoundError(f"{path} missing: build it with .venv313/bin/python -m model_b.prep_haul")
    meta = json.loads(path.with_suffix(".json").read_text())
    if meta["sha256"] != sha256_file(path):
        raise ValueError(f"{path} does not match its sidecar sha256")
    t = pd.read_csv(path).set_index("UID")
    return t, path


def pull_for_mu(p, mu):
    tr = p["transport"]
    if abs(float(mu) - float(tr["baseline_mu"])) < 1e-12:
        return float(tr["pull_kg_per_person"])
    return float(tr["f_person_kgf"]) / float(mu)


def site_specs(p, sites, sea_table=None):
    """DataFrame indexed like `sites` with the per-site constants. Returns (spec, input hashes)."""
    b = p["daybased"]
    lit = b["lit"]
    tr, st, stone = p["transport"], p["stages"], p["stone"]
    rules = b["lit_rules"]
    base = base_rows()
    hashes = {"site_haul_csv": sha256_file(PROC / "site_haul.csv"),
              "site_faces": sha256_file(PROC / "site_faces.parquet")}
    uids = list(sites["UID"])
    B = base.reindex(uids)
    n = len(uids)
    C = np.empty(n)
    L = B["L"].to_numpy(dtype=float).copy()
    cls = B["cls"].to_numpy(dtype=object).copy()
    onout = B["on_outcrop"].to_numpy(dtype=bool).copy()
    mu = np.full(n, float(lit["mu"]))
    oxen = np.full(n, bool(lit["oxen"]))

    def load(name):
        t, path = table_rows(name)
        hashes[f"haul_{TABLE_FILES[name]}"] = sha256_file(path)
        return t.reindex(uids)

    def take(rows, m):
        """Copy the chosen table row (cost, length, class, on-outcrop flag) into the sites selected by m."""
        C[m] = rows["C"].to_numpy(dtype=float)[m]
        L[m] = rows["L"].to_numpy(dtype=float)[m]
        cls[m] = rows["cls"].fillna("").astype(str).to_numpy()[m]
        onout[m] = rows["on_outcrop"].astype(bool).to_numpy()[m]

    base_t = pd.DataFrame({"C": B["C03"].to_numpy(), "L": B["L"].to_numpy(), "cls": B["cls"].to_numpy(),
                           "on_outcrop": B["on_outcrop"].to_numpy()}, index=B.index)
    every = np.ones(n, dtype=bool)
    lay_mh = np.zeros(n)  # ADD-4 L1: rail-laying MH of the site's route (once per site, booked to transport)
    if rules in ("realistic", "realistic_oxen"):
        # 19.6: "Take the mu 0.38 table row. Replace it by the long-route row (mu 0.1 for realistic; mu 0.3 with
        # oxen for realistic_oxen) when the mu 0.38 route length exceeds 1,000 m." Quarry (on-outcrop) and the
        # density class come from the chosen row (SC:881; B11, D056).
        t38 = load("mu0.38")
        long_ = t38["L"].to_numpy(dtype=float) > float(tr["long_min_haul_m"])
        take(t38, every)
        mu[:] = float(tr["mu_short"])
        if rules == "realistic":
            t01 = load("mu0.1")
            if add4_on(p, "rails_cost_choice"):
                # ADD-4 L1: every site, at any distance, takes the cheaper of dry ground (mu 0.38 row) and rails
                # (mu 0.1 row + rail laying); long_min_haul_m is no longer a threshold for rails.
                long_, _, _, lay = rails_by_cost(p, sites, t38, t01)
                lay_mh[long_] = lay[long_]
            take(t01, long_)
            mu[long_] = float(tr["mu_long"])
        else:  # long routes: the mu 0.3 (base) row, drawn by oxen
            take(base_t, long_)
            mu[long_] = float(tr["baseline_mu"])
            oxen[:] = False
            oxen[long_] = True
    elif lit["haul"] == "base":
        C[:] = B["C03"].to_numpy()
    else:
        take(load(lit["haul"]), every)
        if lit["haul"] == "complexfar":  # 19.6: TWR_N >= 3 take the far row and are off-outcrop; others: base row
            far = sites["TWR_N"].to_numpy() >= 3
            take(base_t, ~far)
            onout[far] = False
    if lit["onsite"]:
        C[:] = 0.0
        L[:] = 0.0
        lay_mh[lay_mh > 0] = float(tr.get("rail_lay_mh_per_m", 0.0)) * float(tr["min_haul_flatm"])
    pull = np.array([pull_for_mu(p, m) for m in mu])
    # 19.6 trip; the floor is the resolved transport.min_haul_flatm (ADD-2: 15 unless the row sets its own; D057).
    # It also gives the onsite haul and the unreachable sites' local quarry (C = L = 0 -> the floor in both terms).
    mh = float(tr["min_haul_flatm"])
    trip = np.maximum(C, mh) / float(tr["drag_speed_ms"]) / 3600.0 + np.maximum(L, mh) / float(tr["return_walk_ms"]) \
        / 3600.0 + float(tr["load_unload_h"])
    ox = b["oxen"]
    trip_ox = np.maximum(C, mh) / float(ox["speed_ms"]) / 3600.0 + np.maximum(L, mh) / float(ox["speed_ms"]) / 3600.0 \
        + float(tr["load_unload_h"])
    trip = np.where(oxen, trip_ox, trip)
    # sea (19.6): mode = sea sites use the reference per-crew sea trip; pieces <= payload; hoist work to the pool.
    # Crews keep the 19.6 pull of the scenario's mu (D056, OP085 B7: no sea exception in 19.6 "Pull").
    sea = np.zeros(n, dtype=bool)
    hoist_m = np.zeros(n)
    if sea_table is not None:
        s = pd.read_csv(sea_table).set_index("UID").reindex(uids)
        sea = (s["mode"] == "sea").to_numpy()
        trip = np.where(sea, s["sea_trip_h"].to_numpy(dtype=float), trip)
        hoist_m = np.where(sea, s["hoist_m"].fillna(0.0).to_numpy(dtype=float), 0.0)
        hashes["sea_tables"] = sha256_file(sea_table)
    # density / hardness of the haul row's stone (19.5 lit.density; realistic: on)
    dens_on = bool(lit["density"]) or rules is not None
    wd = float(stone["webster_density_kg_m3"])
    dens = np.array([float(stone["density_kg_m3"].get(c, wd)) for c in cls])
    hard = np.array([float(stone["hardness"].get(c, 1.0)) for c in cls])
    mf = np.where(dens_on, dens / wd, 1.0)
    hard = np.where(dens_on, hard, 1.0)
    spec = pd.DataFrame({"UID": uids, "C": C, "L": L, "cls": cls, "on_outcrop": onout, "mu": mu, "pull": pull,
                         "oxen": oxen, "trip": trip, "sea": sea, "hoist_m": hoist_m, "mf": mf, "hard": hard,
                         "lay_mh": lay_mh})
    spec = spec.join(stage_terms(p, sites, spec, rules).reset_index(drop=True))
    return spec, hashes


def block_law_base(p, n_draws=200_000):
    """Block masses at mf = 1 from the block law (3.3: lognormal(ln median, sigma) clipped to [min, max]),
    n_draws draws of default_rng(0) (as the sea-table builder's mean crew, SC:921). Deterministic."""
    s = p["stone"]
    m = np.random.default_rng(0).lognormal(math.log(float(s["block_median_kg"])), float(s["block_sigma"]), n_draws)
    return np.clip(m, float(s["block_min_kg"]), float(s["block_max_kg"]))


def site_tonnes(p, sites):
    """Target tonnes per site before mf (19.3 / 19.5: 1,350 x TWR_N, or the class tonnes)."""
    b = p["daybased"]
    out = []
    for T in sites["TWR_N"].astype(int):
        if b["lit"]["classes"]:
            out.append(float(next(c for c in b["classes"] if c["min_towers"] <= T <= c["max_towers"])["tonnes"]))
        else:
            out.append(float(p["stone"]["tonnes_per_tower"]) * T)
    return np.array(out)


def transport_mh_estimate(p, tonnes, C, L, cls, pull, base=None):
    """Expected transport MH of a site's towers on one route row (ADD-4 L1 "cheaper"): all trips at crew =
    ceil(m/pull) (19.4 point 5, transport MH = crew x trip) over the expected number of blocks of the block law,
    x the per-crew trip (19.6, floor min_haul_flatm), plus the per-tonne loading of L3. Density on (realistic):
    masses x mf = density(cls)/2386 of the row's stone."""
    tr, stone = p["transport"], p["stone"]
    base = block_law_base(p) if base is None else base
    wd = float(stone["webster_density_kg_m3"])
    mf = np.array([float(stone["density_kg_m3"].get(c, wd)) / wd for c in cls])
    ecrew = np.empty(len(mf))
    for v in np.unique(mf):
        ecrew[mf == v] = float(np.mean(np.ceil(base * v / pull)))
    n_blocks = np.asarray(tonnes, dtype=float) * 1000.0 / float(base.mean())
    mh = float(tr["min_haul_flatm"])
    trip = np.maximum(C, mh) / float(tr["drag_speed_ms"]) / 3600.0 + np.maximum(L, mh) / float(tr["return_walk_ms"]) \
        / 3600.0 + float(tr["load_unload_h"])
    return n_blocks * ecrew * trip + load_ph_per_t(p) * np.asarray(tonnes, dtype=float) * mf


def rails_by_cost(p, sites, t38, t01):
    """ADD-4 L1: per site, rails iff total transport MH on the rails row (mu 0.1, pull f_person_kgf/mu_long) plus
    rail laying (rail_lay_mh_per_m x the rails route's real length, floored at min_haul_flatm like the trip's
    real-m term; once per site) is strictly below the dry-ground row's (mu 0.38). Engine B has no faces: the
    route of each rule is its least-cost table row (B26). Returns (rails, mh_dry, mh_rails_incl_lay, lay)."""
    tr = p["transport"]
    tonnes = site_tonnes(p, sites)
    base = block_law_base(p)
    rows = []
    for t, mu in ((t38, tr["mu_short"]), (t01, tr["mu_long"])):
        rows.append(transport_mh_estimate(p, tonnes, t["C"].to_numpy(dtype=float), t["L"].to_numpy(dtype=float),
                                          t["cls"].fillna("").astype(str).to_numpy(), pull_for_mu(p, mu), base))
    lay = float(tr.get("rail_lay_mh_per_m", 0.0)) * np.maximum(t01["L"].to_numpy(dtype=float),
                                                               float(tr["min_haul_flatm"]))
    mh_rails = rows[1] + lay
    return mh_rails < rows[0], rows[0], mh_rails, lay


def outer_cone_face_m2(geom):
    h = float(geom["tower_height_m"])
    R = float(geom["base_diam_m"]) / 2.0
    r = float(geom["top_diam_m"]) / 2.0
    return math.pi * (R + r) * math.hypot(R - r, h)


def course_mass_shares(geom):
    """Mass (volume) share of each course of a solid truncated cone; the last course is cut at the top
    (copy of model/derived.py course_mass_shares)."""
    h = float(geom["tower_height_m"])
    ch = float(geom["course_height_m"])
    R = float(geom["base_diam_m"]) / 2.0
    r = float(geom["top_diam_m"]) / 2.0
    n = math.ceil(h / ch)
    z = np.minimum(np.arange(n + 1) * ch, h)
    rad = R - (R - r) * z / h
    vol = math.pi * (z[1:] - z[:-1]) / 3.0 * (rad[:-1] ** 2 + rad[:-1] * rad[1:] + rad[1:] ** 2)
    return vol / vol.sum()


def stage_terms(p, sites, spec, rules):
    """Piece-independent stage terms (19.5): q, dr, build, ramp/webster lift, the per-piece lift rate, the
    learning factor, the target tonnes. Lever / stair lift = n_pieces x per-piece rate (added per seed).
    Addendum k (SP-22, OP273): lift is never discounted; learning applies to q, dr and build only."""
    b, st, stone = p["daybased"], p["stages"], p["stone"]
    lit = b["lit"]
    wdh = st["webster_day_hours"]
    geom = st["geometry"]
    wd = float(stone["webster_density_kg_m3"])
    w = course_mass_shares(geom)
    lever_pp = float(np.sum(w * np.arange(len(w)) * st["lever_ph_per_block_course"]))
    stair_pp = (1.0 - w[0]) * st["lever_ph_per_block_course"] * st["stair_lever_last_m"] / geom["course_height_m"]
    face = outer_cone_face_m2(geom)
    fac_extra = face * st["facing_thickness_m"] * (st["facade"]["facade_ph_m3_mid"] - st["facade"]["cyclopean_ph_m3_mid"])
    rp = b["ramp"]
    rho = float(p["ramp"]["earth_density_kg_m3"])  # section-2 key, default 1600 (D056, OP085 B7)
    earth = (rp["dig_ph_m3"] + rho / rp["compaction_kg_ph"]
             + rho / rp["carry_load_kg"] * rp["carry_m"] * rp["carry_h_per_m"]) * rp["build_remove_factor"]
    ramp_v = 0.5 * (rp["h_m"] / rp["slope"]) * rp["h_m"] * rp["width_m"]
    rows = []
    for i, (T, typ) in enumerate(zip(sites["TWR_N"].astype(int), sites["TYPE"].astype(str))):
        if lit["classes"]:
            c = next(c for c in b["classes"] if c["min_towers"] <= T <= c["max_towers"])
            tonnes = float(c["tonnes"])
            qw = c["md"][0] * wdh["quarry"]
            dw = c["md"][1] * wdh["dress"]
            bw = c["md"][2] * wdh["build"]
        else:
            tonnes = float(stone["tonnes_per_tower"]) * T
            qw = st["webster_md_per_tower_quarry"] * wdh["quarry"] * T
            dw = st["webster_md_per_tower_dress"] * wdh["dress"] * T
            bw = st["webster_md_per_tower_build"] * wdh["build"] * T
        vol = tonnes * 1000.0 / wd
        if rules is not None:
            # 19.6 SC:881 joints_low on the outcrop, else scree; ADD-4 L2 (add4.bedrock_everywhere): joints_low
            quarry = "joints_low" if bool(spec["on_outcrop"].iat[i]) or add4_on(p, "bedrock_everywhere") else "scree"
            dress = "none" if T <= 1 else ("webster" if T == 2 else "fine")
            lift = st["lift_rule"]["by_type"].get(typ, st["lift_rule"]["default"])
            learning = True
        else:
            quarry, dress, lift, learning = lit["quarry"], lit["dress"], lit["lift"], bool(lit["learning"])
        q = {"webster": qw, "scree": st["quarry_ph_m3_scree"] * vol, "joints_low": st["quarry_ph_m3_joints_low"] * vol,
             "joints_high": b["quarry_ph_m3_joints_high"] * vol}[quarry]
        if dress == "none":
            dr = 0.0
        elif dress == "fine" and T >= 2:
            dr = dw + fac_extra * T
        else:
            dr = dw
        q *= spec["hard"].iat[i]
        dr *= spec["hard"].iat[i]
        build = bw * (1.0 - st["lift_share_of_build"])
        lift_fixed, lift_pp = 0.0, 0.0
        if lift == "webster":
            lift_fixed = bw * st["lift_share_of_build"]
        elif lift == "lever":
            lift_pp = lever_pp
        elif lift == "stair":
            lift_pp = stair_pp
        else:  # ramp: one straight full-height ramp per tower
            lift_fixed = ramp_v * earth * T
        lf = 1.0
        if learning and T > 1:
            lf = float(np.mean((1.0 - st["learning_rate"]) ** np.arange(T)))
        # addendum k (SP-22, OP273; supersedes SC:851 "... and lift x"): lift (Webster share, ramp, lever / stair
        # per piece) is not discounted; the learning factor applies to the non-lift stages only
        rows.append({"q": q * lf, "dr": dr * lf, "build": build * lf, "lift_fixed": lift_fixed,
                     "lift_pp": lift_pp, "target_t": tonnes})
    return pd.DataFrame(rows)
