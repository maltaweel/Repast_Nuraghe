"""Engine B entry point (SCENARIOS.md section 19).

.venv313/bin/python -m model_b.run --config config.yaml --params data/inputs/params/parameters_headline.yaml \
    --scenario-yaml scenarios/runs/R056.yaml --seeds 1 3 --out DIR [--tag wK] [--subset uids.txt]

Writes DIR/seed_XXX/sites_b.csv and island_b.json per seed (section 22, engine B), DIR/signature[_tag].json and
DIR/timing[_tag].json, mirroring engine A's layout so scripts/run_seeds_parallel.py --engine b can drive it.
One process runs whole seeds over the whole island; a seed's results do not depend on which process runs it.
"""
from __future__ import annotations

import argparse
import gc
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import haul, params
from .sim import IslandB

ROOT = Path(__file__).resolve().parents[1]


def load_sites(cfg, subset=None):
    import geopandas as gpd
    g = gpd.read_file(ROOT / cfg["inputs"]["sites_gpkg"], layer=cfg["inputs"].get("sites_layer", "sites"))
    df = pd.DataFrame({"UID": g["UID"].astype(str), "TYPE": g["TYPE"].astype(str),
                       "TWR_N": g["TWR_N"].fillna(1).astype(int), "x": g.geometry.x, "y": g.geometry.y})
    if subset is not None:
        keep = set(subset)
        missing = keep - set(df["UID"])
        if missing:
            raise ValueError(f"subset UIDs not in the site file: {sorted(missing)[:5]}")
        df = df[df["UID"].isin(keep)].reset_index(drop=True)
    return df


def sea_paths(p, scen):
    """The row's sea table (sea_tables column) when sea.sea_kn is set; else no sea (B02)."""
    kn = p["sea"]["sea_kn"]
    st = (scen.get("sea_tables") or "").strip()
    if kn is None:
        if st:
            raise ValueError("sea_tables given but sea.sea_kn is not set")
        return None, None
    if not st:
        raise ValueError(f"sea.sea_kn={kn} but the scenario names no sea_tables")
    sp = ROOT / st
    import re
    m = re.fullmatch(r"sites_haul_sea([0-9.]+)kn\.csv", sp.name)
    if not m or abs(float(m.group(1)) - float(kn)) > 1e-9:
        raise ValueError(f"sea table {sp.name} does not match sea.sea_kn={kn}")
    pp = sp.parent / f"people_sea{m.group(1)}kn.csv.gz"
    for f in (sp, pp):
        if not f.exists():
            raise FileNotFoundError(f)
    return sp, pp


def help_neighbours(p, sites, people_sea):
    """Per site index i: [(d_eff_m, j)] sorted, for the sites j within help_radius_m of i in STRAIGHT LINE
    (19.4, SC:816: "within 10,000 m (straight line; sea-aware distance when sea is on)"; D056, audit OP085 B2).
    The radius test is always the straight line. With sea on, d_eff(i -> j) = min(straight line, the helpers' sea
    journey from i to j in walking metres = t_sea_h x return_walk_ms x 3600), from the people-table row
    src_UID = i, tgt_UID = j only (the direction the helpers travel; no symmetric min over directions).
    d_eff orders the candidates (nearest first) and prices the walk MH (B15)."""
    R = float(p["daybased"]["help_radius_m"])
    v = float(p["transport"]["return_walk_ms"])
    idx = {u: i for i, u in enumerate(sites["UID"])}
    nb = pd.read_parquet(ROOT / "data/processed/site_neighbours.parquet", columns=["UID_a", "UID_b", "dist_km"])
    if R > nb["dist_km"].max() * 1000.0 + 1.0 and R > 10000.0:
        raise ValueError("help radius beyond the neighbour table")
    nb = nb[nb["UID_a"].isin(idx) & nb["UID_b"].isin(idx) & (nb["dist_km"] * 1000.0 <= R)]
    straight = {}
    for a, b, km in zip(nb["UID_a"], nb["UID_b"], nb["dist_km"]):
        i, j = idx[a], idx[b]
        if i != j:
            straight[(min(i, j), max(i, j))] = km * 1000.0
    d = {}  # directed (i, j): helpers walk from i to j
    for (i, j), dm in straight.items():
        d[(i, j)] = dm
        d[(j, i)] = dm
    if people_sea is not None:
        ps = pd.read_csv(people_sea)
        ps = ps[(ps["kind"] == "site") & ps["src_UID"].isin(idx) & ps["tgt_UID"].isin(idx)]
        for a, b, ts in zip(ps["src_UID"], ps["tgt_UID"], ps["t_sea_h"]):
            key = (idx[a], idx[b])
            if key in d:  # only pairs within the straight-line radius
                d[key] = min(d[key], float(ts) * v * 3600.0)
    out = [[] for _ in range(len(sites))]
    for (i, j), de in d.items():
        out[i].append((de, j))
    for lst in out:
        lst.sort()
    return out


def write_seed(outdir, seed, sig, isl, literature, scen_name):
    d = Path(outdir) / f"seed_{seed:03d}"
    d.mkdir(parents=True, exist_ok=True)
    rows = isl.rows(literature)
    df = pd.DataFrame(rows)
    df.insert(0, "seed", seed)
    fin = df["finished"].astype(bool)
    df = df.drop(columns=["finished"])
    df["run_signature"] = sig
    df.to_csv(d / "sites_b.csv", index=False)
    all_done = bool(isl.finished_all) and len(df) == len(isl.sites) and bool(fin.all())
    if isl.phased:
        last = (df["start_day"] + df["days"] - 1)
        rule = "max over sites of (start_day + days - 1)"
    else:
        last = df["days"]
        rule = "max over sites of days (unphased)"
    j = {"run_signature": sig, "seed": seed, "engine": "B", "scenario": scen_name, "phased": bool(isl.phased),
         "n_sites": int(len(isl.sites)), "n_finished": int(fin.sum()), "finished": all_done,
         "island_days": int(last.max()) if all_done else None, "island_days_rule": rule,
         "island_mh": float(df["mh_total"].sum()), "island_mh_transport": float(df["mh_transport"].sum()),
         "island_mh_other": float(df["mh_other"].sum()), "island_mh_idle": float(df["mh_idle"].sum()),
         "island_mh_help": float(df["mh_help"].sum()), "island_stone_kg": float(df["stone_kg"].sum()),
         "builders_total": int(df["builders"].sum()), "n_coop_total": int(df["n_coop"].sum()),
         "n_splits_total": int(df["n_splits"].sum()), "n_helpers_total": int(df["n_helpers"].sum())}
    if literature:
        for c in ("mh_quarry", "mh_dress", "mh_build", "mh_lift", "ox_h"):
            j[f"island_{c}"] = float(df[c].sum())
    (d / "island_b.json").write_text(json.dumps(j, sort_keys=True, indent=1))
    return j


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--params", required=True)
    ap.add_argument("--scenario-yaml", required=True)
    ap.add_argument("--seeds", nargs=2, type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default=None)
    ap.add_argument("--subset", default=None, help="file of UIDs (smoke tests); else the scenario's `sites`")
    a = ap.parse_args(argv)
    cfg = params.load_yaml(a.config)
    p, scen = params.resolve(a.params, a.scenario_yaml)
    subset = None
    if a.subset:
        subset = [t.strip().strip(",") for t in Path(a.subset).read_text().split() if t.strip() and t.strip() != "UID"]
    elif scen.get("sites") is not None:
        subset = [str(u) for u in (scen["sites"] if isinstance(scen["sites"], list) else [scen["sites"]])]
    sites = load_sites(cfg, subset)
    sea_t, people = sea_paths(p, scen)
    spec, hashes = haul.site_specs(p, sites, sea_t)
    hashes.update({"params_yaml": params.sha256_file(a.params), "constants_yaml": params.sha256_file(params.CONSTANTS),
                   "sites_gpkg": params.sha256_file(ROOT / cfg["inputs"]["sites_gpkg"]),
                   "site_stone_sets": params.sha256_file(ROOT / cfg["inputs"]["stone_sets_csv"])})
    nbrs = None
    if p["daybased"]["inter_site_help"]:
        nbrs = help_neighbours(p, sites, people)
        hashes["site_neighbours"] = params.sha256_file(ROOT / "data/processed/site_neighbours.parquet")
        if people is not None:
            hashes["people_sea"] = params.sha256_file(people)
    if a.subset:
        hashes["subset"] = params.sha256_file(a.subset)
    code = params.code_version()  # D086 (OP261)
    sig = params.run_signature(p, scen, hashes, code)
    lit = params.is_literature(p, scen)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / (f"signature_{a.tag}.json" if a.tag else "signature.json")).write_text(json.dumps(
        {"run_signature": sig, "code_version": code, "engine": "B", "scenario": scen, "inputs": hashes, "params_resolved": p,
         "n_sites": len(sites), "seeds": list(a.seeds), "literature_outputs": lit},
        sort_keys=True, indent=1, default=str))
    timing = {}
    for seed in range(a.seeds[0], a.seeds[1] + 1):
        t0 = time.perf_counter()
        isl = IslandB(p, spec, sites, seed, nbrs).run()
        write_seed(out, seed, sig, isl, lit, scen.get("name", Path(a.scenario_yaml).stem))
        del isl
        gc.collect()
        timing[seed] = time.perf_counter() - t0
    (out / (f"timing_{a.tag}.json" if a.tag else "timing.json")).write_text(json.dumps(
        {"engine": "B", "processes": 1, "n_sites": len(sites), "seconds_per_seed": timing}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
