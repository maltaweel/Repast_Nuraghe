"""Input loading: sites, stone sets, faces, neighbours (INTERFACE part A), with input hashes.

All paths come from the config file (relative to the directory holding it = project root).
If data/processed/site_faces.parquet or site_neighbours.parquet are missing, a PROVISIONAL adapter
builds them from data/processed/site_haul.csv and straight-line distances (flagged in the run
signature as faces_source = provisional_site_haul). The adapter exists only for the smoke test;
real scenario runs must use the preprocessing tables (run.py refuses without --allow-provisional).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from . import mechanisms as mech
from .params import sha256_file


def load_config(config_path):
    config_path = Path(config_path).resolve()
    with open(config_path) as fh:
        cfg = yaml.safe_load(fh)
    cfg["_root"] = str(config_path.parent)
    return cfg


def _path(cfg, rel):
    return Path(cfg["_root"]) / rel


def model_paths(cfg):
    m = cfg.get("model", {}) or {}
    return {
        "sites_gpkg": _path(cfg, cfg["inputs"]["sites_gpkg"]),
        "sites_layer": cfg["inputs"].get("sites_layer", "sites"),
        "stone_sets_csv": _path(cfg, cfg["inputs"]["stone_sets_csv"]),
        "site_faces": _path(cfg, m.get("site_faces_parquet", "data/processed/site_faces.parquet")),
        "site_neighbours": _path(cfg, m.get("site_neighbours_parquet", "data/processed/site_neighbours.parquet")),
        "site_haul_csv": _path(cfg, cfg.get("outputs", {}).get("site_haul_csv", "data/processed/site_haul.csv")),
        # D037: shared reference sea data (both arms). When set, sea options come ONLY from these files.
        "sea_sites_csv": _path(cfg, m["sea_sites_csv"]) if m.get("sea_sites_csv") else None,
        "people_sea_csv": _path(cfg, m["people_sea_csv"]) if m.get("people_sea_csv") else None,
    }


# Parameters that the face-table preprocessing (scripts/prep_faces.py) reads to choose the k faces per site and to
# fill the columns the model reads (C39-faces, D045). The set is the k cheapest distinct faces by mu-0.3 cost C03,
# so drag_speed_ms, return_walk_ms, min_haul_flatm and load_unload_h do not enter it (they only fill the
# reporting column trip_h, which the model does not read): runs overriding them use the headline table (the
# per-speed rebuild of C34 is withdrawn). long_min_haul_m stays: it sets the rails flag and the raster on which
# the stored relay legs are priced. mu_short / mu_long / baseline_mu also need new cost rasters.
FACE_TABLE_KEYS = (
    ("transport", "long_min_haul_m"), ("transport", "mu_short"), ("transport", "mu_long"),
    ("transport", "baseline_mu"), ("transport", "k_quarries"), ("transport", "kbest_max_settle"),
    ("cooperation", "relay_fractions"),
    ("stone", "stone_rule"), ("stone", "allowed_stones"), ("stone", "nodata_snap_radius_cells"),
    ("stone", "rasterize_all_touched"), ("stone", "unreachable_policy"), ("stone", "materiale_map"),
)


def face_table_params(p):
    """The face-table-relevant parameter values of a resolved parameter dict (C39-faces)."""
    return {f"{a}.{b}": p[a][b] for a, b in FACE_TABLE_KEYS}


def check_face_table(p, p_built, faces_path):
    """Refuse a run whose face table was built with other face-table parameters (C39-faces). The table's build
    parameters are face_params.json next to it (variant and stones7 tables), else p_built (the config's
    parameter file, which built the default table). Only FACE_TABLE_KEYS are compared: speed / min-haul keys
    recorded by older face_params.json files are ignored (they do not change the C03 face set)."""
    import json
    side = Path(faces_path).parent / "face_params.json"
    want = face_table_params(p)
    built = json.loads(side.read_text()) if side.exists() else face_table_params(p_built)
    built = {k: built.get(k) for k in want}
    diff = {k: (built.get(k), v) for k, v in want.items() if _norm(built.get(k)) != _norm(v)}
    if diff:
        raise ValueError(f"face table {faces_path} was built with other face-table parameters "
                         f"(built, wanted): {diff}; build it with scripts/runlist.py prep <run_id>")


def _norm(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, list):
        return [_norm(x) for x in v]
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items()}
    return v


SEA_SETS_LISTED = "data/inputs/sea_sets/"  # the prefix RUN_LIST.tsv's sea_tables column names


def sea_sets_rel(st, cfg):
    """D058 (5 Nov 2026): the run list names data/inputs/sea_sets/<set>/...; the clean set reads the same set and
    file from the config's model.sea_sets_dir (data/inputs/sea_sets_v15/, rebuilt at min_haul_flatm 15, ADD-2).
    No key = the listed folder unchanged (release_* snapshots, the debug batch)."""
    st = (st or "").strip()
    d = ((cfg.get("model") or {}).get("sea_sets_dir") or "").rstrip("/")
    if d and st.startswith(SEA_SETS_LISTED):
        return d + "/" + st[len(SEA_SETS_LISTED):]
    return st


def apply_scenario_paths(paths, scen, p, root):
    """Per-run inputs named by the scenario (written by scripts/runlist.py; D041):
    - sea_tables: the row's reference sea table (data/inputs/sea_sets/<set>/sites_haul_sea<kn>kn.csv), with
      the people table people_sea<kn>kn.csv.gz from the same folder; empty = no sea. sea.sea_kn none = no
      sea faces and no helper sea trips, whatever the table.
    - faces_parquet: a face-table variant (C39-faces) or the stones7 tables (R306).
    Without these keys (e.g. headline_P10) the config's paths are used unchanged."""
    import re
    paths = dict(paths)
    root = Path(root)
    no_sea = p["sea"]["sea_kn"] is None or ("sea_tables" in scen and not scen["sea_tables"])
    if no_sea:
        paths["sea_sites_csv"] = None
        paths["people_sea_csv"] = None
        paths["no_sea"] = True
    elif scen.get("sea_tables"):
        sp = root / scen["sea_tables"]
        m = re.fullmatch(r"sites_haul_sea([0-9.]+)kn\.csv", sp.name)
        if not m:
            raise ValueError(f"sea table name {sp.name!r} is not sites_haul_sea<kn>kn.csv")
        if abs(float(m.group(1)) - float(p["sea"]["sea_kn"])) > 1e-9:
            raise ValueError(f"sea table {sp} is for {m.group(1)} kn but sea.sea_kn = {p['sea']['sea_kn']}")
        paths["sea_sites_csv"] = sp
        paths["people_sea_csv"] = sp.parent / f"people_sea{m.group(1)}kn.csv.gz"
        for k in ("sea_sites_csv", "people_sea_csv"):
            if not paths[k].exists():
                raise FileNotFoundError(paths[k])
    if scen.get("faces_parquet"):
        paths["site_faces"] = root / scen["faces_parquet"]
    return paths


def load_sites(paths, subset=None):
    import geopandas as gpd

    g = gpd.read_file(paths["sites_gpkg"], layer=paths["sites_layer"])
    g = g.reset_index(drop=True)
    g["order"] = np.arange(len(g))
    if subset is not None:
        keep = set(subset)
        g = g[g["UID"].isin(keep)].reset_index(drop=True)
        missing = keep - set(g["UID"])
        if missing:
            raise ValueError(f"subset UIDs not in site file: {sorted(missing)[:5]} ...")
    df = pd.DataFrame({
        "UID": g["UID"].astype(str),
        "TYPE": g["TYPE"].astype(str),
        "TWR_N": g["TWR_N"].fillna(1).astype(int),
        "TWR_FILL": g["TWR_FILL"].fillna(0).astype(int) if "TWR_FILL" in g else 0,
        "x": g.geometry.x.astype(float),
        "y": g.geometry.y.astype(float),
    })
    df["uid_int"] = [mech.uid_int(u) for u in df["UID"]]
    return df, g.crs


def read_subset(path):
    if path is None:
        return None
    txt = Path(path).read_text().split()
    return [t.strip().strip(",") for t in txt if t.strip() and t.strip() != "UID"]


def _face_dict(p, row, mode):
    f = {
        "mode": mode,
        "rank": int(row["face_rank"]),
        "face_id": int(row["face_id"]),
        "cls": str(row["source_class"]),
        "on_outcrop": bool(row.get("on_outcrop", False)) if mode == "land" else False,
    }
    if mode == "land":
        L = float(row["L_m"])
        mu = mech.land_mu(p, L)
        rails = mu == p["transport"]["mu_long"]
        f.update(L=L, mu=mu, rails=rails, C03=float(row["C03"]), C=float(row["C01"] if rails else row["C038"]),
                 C038=float(row["C038"]), C01=float(row["C01"]))
        legs = {}
        for fr in p["cooperation"]["relay_fractions"]:
            sfx = f"f{int(round(fr * 100))}"
            cols = [f"leg1_C_{sfx}", f"leg1_L_{sfx}", f"leg2_C_{sfx}", f"leg2_L_{sfx}"]
            if all(c in row and pd.notna(row[c]) for c in cols):
                legs[fr] = tuple(float(row[c]) for c in cols)
            else:  # no hand-off stored (short route): proportional split, never used below relay_min_flatm
                legs[fr] = (fr * f["C"], fr * L, (1 - fr) * f["C"], (1 - fr) * L)
        f["legs"] = legs
        f["region"] = int(row["face_id"])
    else:
        f["region"] = None  # own sea rows (fixtures / legacy tables): a region of their own
        f.update(C1=float(row["C1"]), L1=float(row["L1"]), C2=float(row["C2"]), L2=float(row["L2"]),
                 sea_km=float(row["sea_km"]), hoist_m=float(row.get("hoist_m", 0.0) or 0.0), C03=0.0)
    return f


def apply_site_rule(p, faces, L038=None, towers=None):
    """OP085 O1 (PARAMETERS.md lines 19, 22, 60, 64): technique (joints / scree), stone (mass factor, hardness) and
    friction (dry ground / rails) are fixed ONCE PER SITE from the site's own row = its rank-0 land face, and apply to
    every face the site uses. Each face keeps its own route (C03, L, legs' hand-off points) and its own stone class
    as `face_cls` (reporting); `cls` / `on_outcrop` become the site's. A land face whose own rails flag differs from
    the site's is re-priced on the site's raster: C = C01 (rails) or C038 (dry ground); its stored relay legs (priced
    at the face's own mu) are rescaled by C_site / C_face (the hand-off point, at a fraction of the mu-0.3 cost, and
    the leg lengths are unchanged). Sea faces keep the sea rule's crews (land legs at mu_short, PARAMETERS.md 141)
    and take the site's technique and stone. Mutates and returns the list (idempotent).
    ADD-4 L1 (flag add4.rails_cost_choice, towers = the site's TWR_N given): the site's friction is the cheaper of dry
    ground and rails on face 0's route (mech.choose_rails: expected transport MH of all its towers, rails plus laying),
    not the long_min_haul_m threshold; recorded on face 0 as l1_rails / l1_dry_mh / l1_rails_mh, l1_rails_threshold
    (the D058 rule it replaces). ADD-4 L4 (flag add4.sea_priced_as_charged): a sea face's land legs take the site's
    rule where the sea table gives the leg's mu-0.1 cost (C1_rails / C2_rails; leg_rails); otherwise they stay at the
    sea rule's dry-ground crews (PARAMETERS.md 141). Both flags off: the D058 rule, unchanged."""
    land = [f for f in faces if f["mode"] == "land"]
    if not land:
        return faces
    f0 = land[0]
    s_on, s_cls, s_rails, s_mu = bool(f0["on_outcrop"]), f0["cls"], bool(f0["rails"]), f0["mu"]
    if L038 is not None:  # D058 (gate item 3): rails per site from the site's dry-ground (transport.mu_short) route length
        s_mu = mech.land_mu(p, float(L038))
        s_rails = s_mu == p["transport"]["mu_long"]
    l1 = towers is not None and mech.rails_by_cost(p)
    if l1:
        if "l1_rails" not in f0:  # decided once (idempotent): face 0's own C038 / C01 / L, before any re-pricing
            mf = mech.mass_factor(p, s_cls)
            r, dry, rail = mech.choose_rails(p, int(towers), mf, float(f0["C038"]), float(f0["C01"]), float(f0["L"]))
            f0.update(l1_rails=bool(r), l1_dry_mh=float(dry), l1_rails_mh=float(rail), l1_rails_threshold=bool(s_rails))
        s_rails = f0["l1_rails"]
        s_mu = p["transport"]["mu_long"] if s_rails else p["transport"]["mu_short"]
    l4 = mech.add4_on(p, "sea_priced_as_charged")
    for f in faces:
        if f["mode"] == "sea" and l4:  # L4: the site's rule on each land leg that the table prices on rails
            f["leg_rails"] = tuple(bool(s_rails and f.get(f"C{k}_rails") is not None) for k in (1, 2))
        if "face_cls" not in f:
            f["face_cls"] = f["cls"]
            f["face_on_outcrop"] = f["on_outcrop"]
        f["cls"], f["on_outcrop"] = s_cls, s_on
        if f["mode"] != "land" or bool(f["rails"]) == s_rails:
            continue
        C_old = float(f["C"])
        C_new = float(f["C01"] if s_rails else f["C038"])
        k = C_new / C_old if C_old > 0 else 0.0
        legs = {}
        for fr, (c1, l1, c2, l2) in f["legs"].items():
            legs[fr] = (c1 * k, l1, c2 * k, l2) if C_old > 0 else (fr * C_new, l1, (1 - fr) * C_new, l2)
        f.update(mu=s_mu, rails=s_rails, C=C_new, legs=legs)
    return faces


def sea_regions_path(paths):
    """O15: the reference sea quarry cells' outcrop regions in the face table's numbering (scripts/prep_sea_regions.py),
    next to the face table; None when absent (then a sea face is a region of its own)."""
    fp = Path(paths["site_faces"]).parent / "sea_face_regions.csv"
    return fp if fp.exists() else None


def load_faces(p, paths, uids, allow_provisional=False, towers=None):
    """Return ({UID: [face dicts sorted by (face_rank, mode, face_id)]}, source tag). The site rule (O1) is applied
    to every site's faces. towers: {UID: TWR_N} (ADD-4 L1 prices all the site's towers); read from the site file when
    not given."""
    out, src = _load_faces(p, paths, uids, allow_provisional)
    L038 = site_rails_L038(paths, allow_provisional or src == "provisional_site_haul")
    if towers is None and mech.rails_by_cost(p):
        s, _crs = load_sites(paths, list(uids))
        towers = dict(zip(s["UID"], s["TWR_N"]))
    for u, lst in out.items():
        apply_site_rule(p, lst, None if L038 is None else L038[u], None if towers is None else int(towers[u]))
    return out, src


def site_rails_path(paths):
    """D058: the site's dry-ground route length table (scripts/prep_site_rails.py), next to the face table."""
    return Path(paths["site_faces"]).parent / "site_rails_mu038.csv"


def site_rails_L038(paths, allow_missing=False):
    """{UID: L038_m} or None (only when allow_missing: smoke tests / provisional faces, rails then from face 0)."""
    fp = site_rails_path(paths)
    if not fp.exists():
        if allow_missing:
            return None
        raise FileNotFoundError(f"{fp} missing: build it with scripts/prep_site_rails.py (D058)")
    t = pd.read_csv(fp, usecols=["UID", "L038_m"])
    return dict(zip(t["UID"].astype(str), t["L038_m"].astype(float)))


def _load_faces(p, paths, uids, allow_provisional=False):
    fp = paths["site_faces"]
    if fp.exists():
        df = pd.read_parquet(fp)
        df = df[df["UID"].isin(set(uids))]
        if paths.get("sea_sites_csv") is not None or paths.get("no_sea"):
            df = df[df["mode"] == "land"]  # D037: own sea faces are not model input when reference sea data is set
        out = {u: [] for u in uids}
        # C38: plain dict records instead of iterrows (same values; pd.NA / NaN handled by pd.notna as before)
        for row in df.sort_values(["UID", "face_rank", "mode", "face_id"]).to_dict("records"):
            out[row["UID"]].append(_face_dict(p, row, str(row["mode"])))
        del df
        empty = [u for u, v in out.items() if not v]
        if empty:
            raise ValueError(f"{len(empty)} sites have no face in {fp}: {empty[:5]}")
        if paths.get("sea_sites_csv") is not None:
            for u, f in load_reference_sea_faces(paths["sea_sites_csv"], set(uids), sea_regions_path(paths)).items():
                out[u].append(f)
            return out, "site_faces.parquet[land]+reference_sea"
        if paths.get("no_sea"):
            return out, "site_faces.parquet[land]+no_sea"
        return out, "site_faces.parquet"
    if not allow_provisional:
        raise FileNotFoundError(f"{fp} missing (preprocessing not delivered); use --allow-provisional for smoke tests only")
    h = pd.read_csv(paths["site_haul_csv"]).set_index("UID")
    out = {}
    for u in uids:
        r = h.loc[u]
        C = float(r["haul_raw_flatm"])
        row = {"face_rank": 0, "face_id": 0, "source_class": r["source_class"],
               "on_outcrop": "on_own_outcrop" in str(r["flag"]), "L_m": float(r["path_len_m"]),
               "C03": C, "C038": C, "C01": C}  # PROVISIONAL: mu-0.3 cost used for every mu
        out[u] = [_face_dict(p, row, "land")]
    return out, "provisional_site_haul"


def load_reference_sea_faces(path, uids, regions_path=None):
    """D037 (the lead's rule): one extra sea face per site whose reference mode is 'sea' (46 sites at 2 kn).
    Leg columns are complete only on those rows; land-mode rows add no sea option. The face sits at
    quarry_x/quarry_y, region quarry_region, stone quarry_stone; its trip time is recomputed with the
    sea_trip_formula from the legs, which reproduces the reference sea_trip_h exactly (tested).
    O15: `region` = the face table's outcrop region (face_id numbering) of the quarry cell, from regions_path
    (scripts/prep_sea_regions.py); without it, None (the sea face is a region of its own)."""
    r = pd.read_csv(path)
    r = r[(r["mode"] == "sea") & r["UID"].isin(uids)]
    reg = {}
    if regions_path is not None:
        g = pd.read_csv(regions_path)
        reg = {(int(a), int(b)): int(f) for a, b, f in zip(g["quarry_row"], g["quarry_col"], g["face_id"]) if f > 0}
    out = {}
    for _, row in r.iterrows():
        out[row["UID"]] = {
            "region": reg.get((int(row["quarry_row"]), int(row["quarry_col"]))),
            "mode": "sea", "rank": 0, "face_id": int(row["quarry_region"]), "cls": str(row["quarry_stone"]),
            "on_outcrop": False,
            "C1": float(row["haul_flatm_1"]), "L1": float(row["haul_m_1"]),
            "C2": float(row["haul_flatm_2"]), "L2": float(row["haul_m_2"]),
            "sea_km": float(row["sea_km"]), "hoist_m": float(row["hoist_m"] if pd.notna(row["hoist_m"]) else 0.0),
            "C03": 0.0, "ref_sea_trip_h": float(row["sea_trip_h"]),
        }
        for k in (1, 2):  # ADD-4 L4: the land leg's cost at mu_long, where the sea table gives it (SEA_RAILS_COLS)
            c = SEA_RAILS_COLS[k - 1]
            if c in row and pd.notna(row[c]):
                out[row["UID"]][f"C{k}_rails"] = float(row[c])
    return out


# ADD-4 L4: columns of a sea table holding each land leg's drag cost at mu_long (flat-m). The v15 tables have none
# (land legs then stay at the dry-ground crews of PARAMETERS.md 141); the v16 sets are to provide them.
SEA_RAILS_COLS = ("haul_flatm01_1", "haul_flatm01_2")


def load_people_sea(path):
    """D037: helper sea trips {(src_UID, tgt_UID): t_sea_h}. Header-only file = no helper sea trips."""
    if path is None:
        return None
    df = pd.read_csv(path)
    return {(a, b): float(t) for a, b, t in zip(df["src_UID"], df["tgt_UID"], df["t_sea_h"])}


def load_neighbours(p, paths, sites, allow_provisional=False, p_built=None):
    """Symmetric neighbour lists {UID: [(UID_b, dist_km, travel_h)]} within R_m, sorted by UID_b.
    travel_h = walk_h, or sea_people_h when that is shorter.
    p_built: the parameters the neighbour table was built with (the config's parameter file). If the run's
    return_walk_ms differs, walk_h (straight line / return_walk_ms) is rescaled exactly; an R_m beyond the
    built radius is refused (the table holds no pairs beyond it) (C36)."""
    R_km = p["cooperation"]["R_m"] / 1000.0
    walk_scale = None
    if p_built is not None:
        if p["cooperation"]["R_m"] > p_built["cooperation"]["R_m"]:
            raise ValueError(f"cooperation.R_m {p['cooperation']['R_m']} exceeds the neighbour table radius "
                             f"{p_built['cooperation']['R_m']}: rebuild site_neighbours.parquet")
        v0, v1 = float(p_built["transport"]["return_walk_ms"]), float(p["transport"]["return_walk_ms"])
        if v0 != v1:
            walk_scale = v0 / v1
    uids = set(sites["UID"])
    fp = paths["site_neighbours"]
    nb = {u: [] for u in sites["UID"]}
    if fp.exists():
        df = pd.read_parquet(fp)
        df = df[df["UID_a"].isin(uids) & df["UID_b"].isin(uids) & (df["dist_km"] <= R_km)]
        seen = set()
        sp = df["sea_people_h"].to_numpy(dtype=float) if "sea_people_h" in df else np.full(len(df), np.nan)
        ps = load_people_sea(paths.get("people_sea_csv"))
        if paths.get("no_sea"):  # sea.sea_kn none / empty sea_tables: no helper sea trips
            ps = {}
        wh = df["walk_h"].to_numpy(dtype=float)
        if walk_scale is not None:
            wh = wh * walk_scale
        if ps is not None:  # D037: helper sea trips only from the reference people file
            sp = np.full(len(df), np.nan)
            if ps:
                sp = np.array([ps.get((a, b), ps.get((b, a), np.nan)) for a, b in zip(df["UID_a"], df["UID_b"])],
                              dtype=float)
        # travel_h = walk_h, or the sea journey when shorter (C38: vectorised, same values)
        th = np.where(np.isnan(sp), wh, np.minimum(wh, np.where(np.isnan(sp), np.inf, sp)))
        A, B = df["UID_a"].tolist(), df["UID_b"].tolist()
        DK, TH = df["dist_km"].to_numpy(dtype=float).tolist(), th.tolist()
        dup = df.duplicated(["UID_a", "UID_b"]).any() or (df["UID_a"] > df["UID_b"]).any()
        for a, b, dk, t in zip(A, B, DK, TH):
            if a == b:
                continue
            if dup:
                for x, y in ((a, b), (b, a)):
                    if (x, y) not in seen:
                        seen.add((x, y))
                        nb[x].append((y, dk, t))
            else:  # unique UID_a < UID_b pairs: no pair is seen twice
                nb[a].append((b, dk, t))
                nb[b].append((a, dk, t))
        src = "site_neighbours.parquet"
    else:
        if not allow_provisional:
            raise FileNotFoundError(f"{fp} missing; use --allow-provisional for smoke tests only")
        xy = sites[["x", "y"]].to_numpy()
        U = sites["UID"].to_numpy()
        walk = p["transport"]["return_walk_ms"]
        for i in range(len(U)):
            dd = np.hypot(xy[:, 0] - xy[i, 0], xy[:, 1] - xy[i, 1])
            for j in np.nonzero(dd <= p["cooperation"]["R_m"])[0]:
                if j != i:
                    nb[U[i]].append((U[j], dd[j] / 1000.0, dd[j] / walk / 3600.0))
        src = "provisional_straight_line"
    for u in nb:
        nb[u].sort()
    return nb, src


def input_hashes(paths, params_path, faces_src, nb_src, subset_path=None):
    h = {"params_yaml": sha256_file(params_path),
         "sites_gpkg": sha256_file(paths["sites_gpkg"]),
         "stone_sets_csv": sha256_file(paths["stone_sets_csv"]),
         "faces_source": faces_src, "neighbours_source": nb_src}
    h["site_faces"] = sha256_file(paths["site_faces"]) if str(faces_src).startswith("site_faces.parquet") else sha256_file(paths["site_haul_csv"])
    if nb_src == "site_neighbours.parquet":
        h["site_neighbours"] = sha256_file(paths["site_neighbours"])
    for k in ("sea_sites_csv", "people_sea_csv"):
        if paths.get(k) is not None:
            h[k] = sha256_file(paths[k])
    if paths.get("sea_sites_csv") is not None and sea_regions_path(paths) is not None:  # O15
        h["sea_face_regions"] = sha256_file(sea_regions_path(paths))
    if str(faces_src).startswith("site_faces.parquet") and site_rails_path(paths).exists():  # D058
        h["site_rails_mu038"] = sha256_file(site_rails_path(paths))
    if subset_path:
        h["subset"] = sha256_file(subset_path)
    return h
