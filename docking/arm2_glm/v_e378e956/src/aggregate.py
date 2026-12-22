#!/usr/bin/env python3
"""Aggregate headline results into deliverable outputs (§6 of the brief).

Reads results/headline/ (summary.json, done_season.npy, per_site_mh_seed*.csv) and writes:
- results/headline/master_table.csv: per seed: island man-hours, man-days, total seasons,
  average years per nuraghe, share of nuraghi simulated (100%);
- results/headline/per_site_mh.csv: per site: mean/min/max man-hours across seeds by stage
  and total (CSV; shapefile built with the sites layer on demand);
- results/headline/README.txt: run signature and how to reproduce.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import os
RES = ROOT / os.environ.get("NURAGHE_AGG_DIR", "results/headline")
STAGES = ("quarry", "dress", "transport", "build", "lift")


def main():
    summary = json.loads((RES / "summary.json").read_text())
    done = np.load(RES / "done_season.npy")          # (n_seeds, n_sites)
    n_seeds = len(summary["seeds"])
    seeds = sorted(summary["seeds"])  # numeric order (fragments glob lexicographically)

    # per-seed master table
    site_total = np.zeros((n_seeds, done.shape[1]))
    mh = np.zeros((n_seeds, len(STAGES)))
    for i in range(n_seeds):
        f = RES / f"per_site_mh_seed{seeds[i]}.csv"
        df = pd.read_csv(f).set_index("uid")
        site_total[i] = df.sum(axis=1).to_numpy()
        mh[i] = [summary["mh_by_stage"][s_][i] for s_ in STAGES]
    master = pd.DataFrame({
        "seed": seeds,
        "island_mh": site_total.sum(axis=1),
        "island_man_days": site_total.sum(axis=1) / 8.0,
        "total_seasons": summary["total_seasons"],
        "avg_years_per_nuraghe": np.array(summary["total_seasons"]) / done.shape[1],
        "pct_nuraghi_simulated": 100.0,
    })
    for k, s_ in enumerate(STAGES):
        master[f"mh_{s_}"] = mh[:, k]
    master["run_signature"] = summary["run_signature"]
    master.to_csv(RES / "master_table.csv", index=False)

    # per-site aggregates across seeds
    uids = pd.read_csv(RES / f"per_site_mh_seed{seeds[0]}.csv")["uid"]
    agg = pd.DataFrame({"uid": uids})
    for s_ in STAGES:
        cols = np.zeros((n_seeds, len(uids)))
        for i in range(n_seeds):
            df = pd.read_csv(RES / f"per_site_mh_seed{seeds[i]}.csv").set_index("uid")
            cols[i] = df[f"mh_{s_}"].reindex(uids).to_numpy()
        agg[f"mh_{s_}_mean"] = cols.mean(axis=0)
        agg[f"mh_{s_}_min"] = cols.min(axis=0)
        agg[f"mh_{s_}_max"] = cols.max(axis=0)
    tot = np.zeros((n_seeds, len(uids)))
    for i in range(n_seeds):
        df = pd.read_csv(RES / f"per_site_mh_seed{seeds[i]}.csv").set_index("uid")
        tot[i] = df.sum(axis=1).reindex(uids).to_numpy()
    agg["mh_total_mean"] = tot.mean(axis=0)
    agg["mh_total_min"] = tot.min(axis=0)
    agg["mh_total_max"] = tot.max(axis=0)
    agg["done_season_mean"] = done.mean(axis=0).round(1)
    agg["done_season_min"] = done.min(axis=0)
    agg["done_season_max"] = done.max(axis=0)
    agg.to_csv(RES / "per_site_mh.csv", index=False)

    sig = hashlib.sha256((RES / "master_table.csv").read_text().encode()).hexdigest()[:16]
    (RES / "README.txt").write_text(
        f"Headline run (P10, seeds {seeds[0]}-{seeds[-1]} inclusive, sea per parameters_headline.yaml)\n"
        f"run signature: {summary['run_signature']}\n"
        f"aggregate signature: {sig}\n"
        "Reproduce: mpirun -np K .venv/bin/python src/model/mpi_runner.py\n"
        "Inputs: config.yaml; hashes in the run check-in to the project lead.\n")
    print(f"master_table: {len(master)} seeds | per_site: {len(agg)} sites")
    print(master[["seed", "island_mh", "total_seasons"]].head(3).to_string())


if __name__ == "__main__":
    main()
