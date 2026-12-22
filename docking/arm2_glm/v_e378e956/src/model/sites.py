"""Site loading: the shared site set, stone sets, sourcing haul tables.

Produces the per-site static frame used by every run:
    uid, uid_int, towers, type, stone_class, on_outcrop, C30/C38/C01 (flatm at each mu),
    L_real_m, residents draw inputs.

Env NURAGHE_STONES7=1: the stone.stone_rule=stones7 frame (SCENARIOS.md 17) — winner
class and haul values from the passed stones7 build (sourcing_stones7.csv /
haul_tables_stones7.csv, gate-checked by the lead 2026-11-04).
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio

ROOT = Path(__file__).resolve().parents[2]


def uid_int(uid: str) -> int:
    """Numeric part of the site UID (parameters_headline.yaml: seeds.site_stream)."""
    return int("".join(ch for ch in uid if ch.isdigit()))


def load_sites(sea_table: str | None = None) -> pd.DataFrame:
    """sea_table: override path to a reference sea file (per-run sea_sets row)."""
    sites = gpd.read_file(ROOT / "data/used/sites.gpkg")
    df = pd.DataFrame({
        "uid": sites["uid"],
        "uid_int": sites["uid"].map(uid_int),
        "towers": sites["towers"].astype(int),
        "type": sites["type"],
        "x": sites.geometry.x,
        "y": sites.geometry.y,
    })
    sets = pd.read_csv((ROOT / "../data/inputs/stone/site_stone_sets.csv").resolve())
    df = df.merge(sets[["UID", "stone_set", "Q_SRC"]], left_on="uid", right_on="UID").drop(columns="UID")
    stones7 = os.environ.get("NURAGHE_STONES7") == "1"
    src_name = "data/used/sourcing_stones7.csv" if stones7 else "data/used/sourcing.csv"
    src = pd.read_csv(ROOT / src_name)
    cols = ["uid", "haul_flatm", "stone_class", "flags"]
    if "quarry_x_25832" in src.columns:   # quarry point for handover walks
        cols += ["quarry_x_25832", "quarry_y_25832"]
    df = df.merge(src[cols], on="uid", suffixes=("", "_src"))
    if stones7:
        hauls = pd.read_csv(ROOT / "data/used/haul_tables_stones7.csv")
        df = df.merge(hauls[["uid", "C30", "C38", "C01", "L_real_m"]], on="uid", how="left")
    else:
        # the gate-checked table is the single authoritative source (D-034a); the
        # per-class cache fragments are stale intermediates (818 C38 deltas vs the table)
        hauls = pd.read_csv(ROOT / "data/used/haul_tables.csv")
        df = df.merge(hauls[["uid", "C30", "C38", "C01", "L_real_m"]], on="uid", how="left")
    # A3 (addendum 3): the rails/near rule reads the site's OWN mu-0.38 route
    # length, which is a different route than the mu-0.3 winner whose length is
    # L_real_m; the lengths live in their own file so the hash-checked tables
    # stay byte-identical
    len38 = ROOT / ("data/used/haul_len38_stones7.csv" if stones7
                    else "data/used/haul_len38.csv")
    if len38.is_file():
        l38 = pd.read_csv(len38)
        df = df.merge(l38[["uid", "L38"]], on="uid", how="left")
    # Canonical sea table (D-026): the model reads the reference file verbatim.
    # trip_h is the mode-selected per-crew trip (sea row = extra face, same stone class;
    # mode not binding: trip_h already equals the cheaper of land/sea on every row).
    sea_file = Path(sea_table).resolve() if sea_table else \
        (ROOT / "../data/inputs/sea_sets_v15/headline/sites_haul_sea2kn.csv").resolve()
    # Gate fix (5 Nov): rows naming no sea set used data/inputs/sea/, the old
    # 100-floor table; the default is now the v15 headline set.
    sea = pd.read_csv(sea_file).rename(columns={"UID": "uid"})
    sea_cols = ["uid", "mode", "trip_h", "land_trip_h", "sea_trip_h", "sea_km",
                "haul_flatm_1", "haul_m_1", "haul_flatm_2", "haul_m_2",
                "hoist_a_m", "on_outcrop", "quarry_region",
                "d_coast_m", "quarry_stone"]
    # OP121-2: the sea table's quarry point (SC:183: the place is the quarry
    # point; sea faces must never fall back to (0, 0))
    if "quarry_x" in sea.columns:
        sea_cols += ["quarry_x", "quarry_y"]
    df = df.merge(sea[sea_cols], on="uid", how="left",
                  suffixes=("", "_seafile"))
    # rails rule (parameters_headline.yaml transport.long_min_haul_m): dry route > 1,000 m
    df["use_rails"] = df["C38"].notna() & (df["L_real_m"] > 1000)
    df["C_site"] = np.where(df["use_rails"], df["C01"], df["C38"])
    df.attrs["sea_table"] = str(sea_file)   # F28: set AFTER the merges (they
    # rebuild the frame and drop attrs)
    return df


def on_outcrop_mask(df: pd.DataFrame) -> np.ndarray:
    """True where the site sits on an outcrop cell of its own winning class
    (stone.quarry_rule on_outcrop)."""
    lith = gpd.read_file((ROOT / "../data/inputs/geology/sardinia_lithology_25832.shp").resolve())
    classes = sorted(lith.loc[lith["BUILDSTONE"] == 1, "STONE"].unique())
    codes = {c: i + 1 for i, c in enumerate(classes)}
    from rasterio.features import rasterize
    sites = gpd.read_file(ROOT / "data/used/sites.gpkg")
    with rasterio.open((ROOT / "../data/inputs/costsurface/sardinia_drag_cost_8dir_mu03_25832_int.tif").resolve()) as dc:
        shapes = [(geom, codes[st]) for st, geom in zip(lith["STONE"], lith.geometry) if st in codes]
        grid = rasterize(shapes, out_shape=(dc.height, dc.width), transform=dc.transform, fill=255, dtype="uint8")
        transform = dc.transform
    from rasterio.transform import rowcol
    win = df["stone_class"] if "stone_class" in df else df["stone_class_src"]
    out = np.zeros(len(df), dtype=bool)
    for i, (x, y, cls) in enumerate(zip(sites.geometry.x, sites.geometry.y, win)):
        if cls not in codes:
            continue
        r, c = rowcol(transform, x, y)
        if 0 <= r < grid.shape[0] and 0 <= c < grid.shape[1]:
            out[i] = grid[r, c] == codes[cls]
    return out
