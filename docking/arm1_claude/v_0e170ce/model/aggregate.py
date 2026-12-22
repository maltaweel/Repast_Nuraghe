"""Aggregate per-site outputs across seeds: mean / min / max per site -> CSV + GPKG.

.venv/bin/python -m model.aggregate --config config.yaml --run results/<version>/<scenario>/
Writes <run>/aggregate_sites.csv and <run>/aggregate_sites.gpkg (layer 'sites', site geometry from the
site file named in the config), both carrying the run signature.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from . import inputs

VALUE_COLS = ["mh_quarry", "mh_dress", "mh_transport", "mh_build", "mh_lift", "mh_setup", "mh_split",
              "mh_helper_walk", "mh_total", "mh_own", "mh_by_helpers", "mh_given", "years", "start_season",
              "finish_season", "residents", "builders", "n_help_received", "n_help_given"]


def aggregate(run_dir, config_path):
    run = Path(run_dir)
    sig = json.loads((run / "signature.json").read_text())["run_signature"]
    files = sorted(run.glob("seed_*/sites.csv"))
    if not files:
        raise FileNotFoundError(f"no seed_*/sites.csv under {run}")
    df = pd.concat([pd.read_csv(f, dtype={"run_signature": str}) for f in files], ignore_index=True)  # all-digit signatures stay str
    if set(df["run_signature"]) != {sig}:
        raise ValueError("seed outputs carry different run signatures")
    cols = [c for c in VALUE_COLS if c in df]
    g = df.groupby("UID", sort=True)
    agg = g[cols].agg(["mean", "min", "max"])
    agg.columns = [f"{c}_{s}" for c, s in agg.columns]
    first = g[["TYPE", "TWR_N", "stone_class"]].first()
    out = first.join(agg).reset_index()
    out.insert(1, "n_seeds", g.size().values)
    out["run_signature"] = sig
    out.to_csv(run / "aggregate_sites.csv", index=False)
    import geopandas as gpd
    cfg = inputs.load_config(config_path)
    paths = inputs.model_paths(cfg)
    geo = gpd.read_file(paths["sites_gpkg"], layer=paths["sites_layer"])[["UID", "geometry"]]
    gdf = geo.merge(out, on="UID", how="inner")
    gpkg = run / "aggregate_sites.gpkg"
    if gpkg.exists():
        gpkg.unlink()
    gpd.GeoDataFrame(gdf, geometry="geometry", crs=geo.crs).to_file(gpkg, layer="sites", driver="GPKG")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--run", required=True)
    a = ap.parse_args(argv)
    out = aggregate(a.run, a.config)
    print(f"aggregated {len(out)} sites -> {a.run}/aggregate_sites.csv, .gpkg")


if __name__ == "__main__":
    main()
