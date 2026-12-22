#!/usr/bin/env python3
"""Preprocessing for the nuraghe-construction ABM.

Builds every model input from Nurnet's data (GeoPortal) into data/used/, per config.yaml.
Subcommands: sites, lithology, aux, costsurface, report. Run: preprocess.py <cmd> [--config path]

Sources
- sites:      nurnet.sito (5 standing nuraghe typologies) + tower counts (D-004)
- lithology:  nurnet.litologia + legend from d1_dev.arricchimento_siti (D-006/D-014)
- aux:        nurnet.popolazione_nuragica, nurai_nav.coastline
- costsurface: Copernicus GLO-30 (30 m) mosaic -> anisotropic drag cost (D-002)
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
from sqlalchemy import create_engine, text

CORE_TYPOLOGIES = [
    "Nuraghe monotorre",
    "Nuraghe",
    "Nuraghe polilobato",
    "Nuraghe complesso",
    "Nuraghe non classificato",
]
# Allowed fallback families (D-006, the lead): limestone, metamorphic, basalt, granite.
ALLOWED_FAMILIES = ["basalt", "granite", "limestone", "metamorphic"]

ROOT = Path(__file__).resolve().parent.parent


def get_engine(cfg_path: str):
    """Read-only connection; credentials never printed."""
    from urllib.parse import quote_plus
    db = os.environ  # GEO_DB_SECRET (credentials file), GEO_DB_USER, GEO_DB_NAME; GEO_DB_HOST, GEO_DB_PORT optional
    pw_file = Path(db["GEO_DB_SECRET"])
    pw = pw_file.read_text().strip().split(":", 1)[-1]
    url = (f"postgresql+psycopg2://{db['GEO_DB_USER']}:{quote_plus(pw)}@{db.get('GEO_DB_HOST', 'localhost')}:"
           f"{db.get('GEO_DB_PORT', '5432')}/{db['GEO_DB_NAME']}")
    return create_engine(url, connect_args={"application_name": "nuraghe-abm"})


# ---------------------------------------------------------------- sites
# The site set is the shared cross-model file (the lead, 2026-11-04): 7,167 sites, EPSG:25832,
# TWR_N used exactly as given, TWR_FILL=1 means the tower count was assumed, STONE_REC is
# the recorded building stone (as in Nurnet's data). Locations come from the file untouched.
def cmd_sites(cfg: dict):
    shared = (ROOT / cfg["data"]["shared"]["site_file"]).resolve()
    g = gpd.read_file(shared)
    if len(g) != 7167:
        raise ValueError(f"shared site file has {len(g)} rows, expected 7167")
    if g.crs is None or g.crs.to_epsg() != 25832:
        raise ValueError(f"unexpected CRS: {g.crs}")
    g["towers"] = g["TWR_N"].astype(int)
    g["towers_assumed"] = g["TWR_FILL"].astype(int) == 1
    g["stone_rec"] = g["STONE_REC"].astype(object).where(g["STONE_REC"].notna(), "")
    # recorded stone that actually names a material ('Non determinato' = unknown)
    g["stone_known"] = ~g["stone_rec"].str.strip().str.lower().isin(
        ["non determinato", "non determinabile", ""])
    g = g.rename(columns={"UID": "uid", "NAME": "name", "TYPE": "type",
                          "COMUNE": "comune", "PROVINCIA": "provincia"})
    g = g.drop(columns=["STONE_REC"])  # stored as stone_rec; same name case-duplicates in GPKG
    out = ROOT / cfg["data"]["sources"]["sites"]["file"]
    out.parent.mkdir(parents=True, exist_ok=True)
    g.to_file(out, driver="GPKG")
    print(f"sites: {len(g)} -> {out} (crs {g.crs.to_epsg()})")
    print(f"  towers total: {g['towers'].sum():.0f} | stated: {(~g['towers_assumed']).sum()} | assumed: {g['towers_assumed'].sum()}")
    print(f"  stone recorded: {g['stone_known'].sum()} | unknown: {(~g['stone_known']).sum()}")
    print(g.groupby("type")["towers"].agg(["count", "sum"]).to_string())


# ---------------------------------------------------------------- lithology
def cmd_lithology(cfg: dict):
    eng = get_engine(cfg)
    legend = pd.read_sql(text(
        "SELECT DISTINCT lito_cod, lito_famiglia, lito_semplice, litologia "
        "FROM d1_dev.arricchimento_siti WHERE lito_cod IS NOT NULL"
    ), eng).drop_duplicates("lito_cod").sort_values("lito_cod")
    leg_path = ROOT / "data/used/lithology_legend.csv"
    leg_path.parent.mkdir(parents=True, exist_ok=True)
    legend.to_csv(leg_path, index=False)
    print(f"legend: {len(legend)} classes -> {leg_path}")

    fam_map, allowed = family_map(legend)
    lith = gpd.read_postgis(text(
        "SELECT liv_2, geom FROM nurnet.litologia WHERE geom IS NOT NULL"
    ), eng, geom_col="geom")
    lith["family"] = lith["liv_2"].map(fam_map).fillna("other")
    lith["allowed_source"] = lith["family"].isin(ALLOWED_FAMILIES)
    # 138 invalid ring self-intersections reported by profiling; make_valid fixes simple cases.
    valid = gpd.GeoSeries(lith.geometry, crs=lith.crs).make_valid()
    lith = lith.drop(columns=lith.active_geometry_name).set_geometry(valid)
    out = ROOT / cfg["data"]["sources"]["lithology"]["file"]
    lith.to_file(out, driver="GPKG")
    print(f"lithology: {len(lith)} polygons -> {out}")
    print(lith["family"].value_counts().head(12))
    print("allowed-source polygons:", int(lith["allowed_source"].sum()))


# Explicit lito_cod -> family map (D-006/D-014). Allowed fallback families per the lead:
# limestone, metamorphic, basalt, granite. A3.2 dykes are basic (basaltic) composition per
# the legend description; A3.1 dykes are acid -> other. Alluvial/elastic deposits, trachyte,
# andesite, porphyry, marl alternations and lakes are never quarry sources.
CODE_FAMILY = {
    "A1.1": "granite", "A1.2": "granite", "A1.3": "granite", "A1.4": "granite",
    "A1.5": "granite",   # gabbri/dioriti, same legend class 'Graniti e subordinatamente dioriti'
    "A1.6": "granite",   # sieniti, same class
    "A2.1": "other", "A2.2": "other",        # rioliti/daciti; trachiti/lipariti/tufi
    "A2.3": "basalt", "A2.5": "basalt", "A2.6": "basalt",
    "A2.4": "other",                          # andesiti
    "A2.7": "other",                          # trachiti, latiti
    "A3.1": "other",                          # filoni acidi
    "A3.2": "basalt",                         # filoni basici (basaltici)
    "B1.1": "metamorphic", "B1.2": "metamorphic", "B1.3": "metamorphic", "B1.4": "metamorphic",
    "B2.1": "metamorphic", "B2.2": "metamorphic",  # marmi
    "C1.1": "other", "C1.2": "other", "C1.3": "other", "C1.4": "other", "C1.5": "other",
    "C1.6": "other", "C1.7": "other", "C1.8": "other", "C1.9": "other",
    "C2.1": "limestone", "C2.2": "limestone",
    "C3.1": "other", "D1.1": "other", "Cn": "other", "Lg": "other",
}


def family_map(legend: pd.DataFrame) -> tuple[dict, set]:
    """Map lito_cod -> broad family; codes absent from the site legend stay explicit."""
    m = dict(CODE_FAMILY)
    for _, r in legend.iterrows():           # any new code in the legend defaults to other
        m.setdefault(r["lito_cod"], "other")
    return m, set(ALLOWED_FAMILIES)


# ---------------------------------------------------------------- aux layers
def cmd_aux(cfg: dict):
    eng = get_engine(cfg)
    pop = pd.read_sql(text("SELECT * FROM nurnet.popolazione_nuragica"), eng)
    pop_path = ROOT / cfg["data"]["sources"]["population"]["file"]
    pop.to_csv(pop_path, index=False)
    print(f"population: {len(pop)} comuni -> {pop_path}; ab_nur_cen sum = {pop['ab_nur_cen'].sum():,.0f}")
    coast = gpd.read_postgis(text(
        "SELECT geom FROM nurai_nav.coastline WHERE geom IS NOT NULL"
    ), eng, geom_col="geom").to_crs("EPSG:4326")
    coast_path = ROOT / cfg["data"]["sources"]["coastline"]["file"]
    coast.to_file(coast_path, driver="GPKG")
    print(f"coastline: {len(coast)} lines -> {coast_path}")


# ---------------------------------------------------------------- cost surface
def cmd_costsurface(cfg: dict):
    """Mosaic Copernicus GLO-30, build the anisotropic drag-cost surface, save ONE compressed file."""
    import rioxarray as rxr
    import xarray as xr
    tile_dir = ROOT / "data/raw/glo30"
    tiles = sorted(tile_dir.glob("*.tif"))
    if not tiles:
        sys.exit("no GLO-30 tiles found; run src/fetch_glo30.sh first")
    das = [rxr.open_rasterio(t, masked=True).squeeze(drop=True) for t in tiles]
    dem = xr.merge([d.rename("elev").to_dataset() for d in das]) if False else None
    # rioxarray merge
    from rioxarray.merge import merge_arrays
    dem = merge_arrays(das, nodata=np.nan).rename("elev")
    # coast bound: lithology extent defines the island; clip to it plus 5 km sea margin
    eng = get_engine(cfg)
    island = gpd.read_postgis(text(
        "SELECT ST_Union(geom) AS geom FROM nurnet.litologia"
    ), eng, geom_col="geom").to_crs("EPSG:4326")
    dem = dem.rio.clip_box(*island.total_bounds, padded=True)
    elev = dem.rio.reproject("EPSG:32632", resolution=30)

    # slope in percent (rise/run) from the 30 m grid
    dy, dx = np.gradient(elev.values, 30.0)
    slope = np.hypot(dx, dy)  # unitless rise/run
    slope_da = elev.copy(data=slope).rename("slope")

    # Anisotropic drag cost (D-002/D-012; literature rates at model time, geometric part here):
    # cost is direction-dependent: Uphill costlier than downhill via signed gradient components.
    sy, sx = np.gradient(elev.values, 30.0)
    north = elev.copy(data=np.clip(1.0 + 6.0 * sy, 0.1, None)).rename("cost_north")   # moving upslope (+y)
    south = elev.copy(data=np.clip(1.0 - 6.0 * sy, 0.1, None)).rename("cost_south")
    east = elev.copy(data=np.clip(1.0 + 6.0 * sx, 0.1, None)).rename("cost_east")
    west = elev.copy(data=np.clip(1.0 - 6.0 * sx, 0.1, None)).rename("cost_west")

    ds = xr.merge([elev.rename("elevation"), slope_da, north, south, east, west])
    out = ROOT / cfg["data"]["sources"]["dem"]["file"]
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".zarr":
        ds.to_zarr(out, mode="w", consolidated=True, zarr_format=2)
    else:
        ds.to_netcdf(out)
    print(f"cost surface: {dict(ds.sizes)} -> {out}")
    print(f"  elevation range: {float(ds.elevation.min()):.0f}..{float(ds.elevation.max()):.0f} m")


# ---------------------------------------------------------------- report
def cmd_report(cfg: dict):
    s = gpd.read_file(ROOT / cfg["data"]["sources"]["sites"]["file"])
    print("== sites ==")
    print(f"rows: {len(s)} | towers: {s['towers'].sum():.0f} | assumed-1: {int(s['towers_assumed'].sum())}")
    print(s.groupby("tipologia")["towers"].agg(["count", "sum"]).to_string())
    for key in ("lithology", "population", "coastline"):
        p = ROOT / cfg["data"]["sources"][key]["file"]
        print(f"== {key}: {'OK' if p.exists() else 'MISSING'} {p}")
    d = ROOT / cfg["data"]["sources"]["dem"]["file"]
    print(f"== dem: {'OK' if d.exists() else 'MISSING'} {d}")


def main():
    sys.path.insert(0, str(ROOT))
    import yaml
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sites", "lithology", "aux", "costsurface", "report"])
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    a = ap.parse_args()
    cfg = yaml.safe_load(Path(a.config).read_text())
    dict(sites=cmd_sites, lithology=cmd_lithology, aux=cmd_aux,
         costsurface=cmd_costsurface, report=cmd_report)[a.cmd](cfg)


if __name__ == "__main__":
    main()
