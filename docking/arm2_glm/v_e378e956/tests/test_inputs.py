"""Input-layer tests: the shared cross-model files and the model copy of the site set.

Every test here must pass before any model run; the identity test in test_identity.py
depends on the same inputs.
"""
from pathlib import Path
import hashlib
import subprocess

import geopandas as gpd
import numpy as np
import pytest
import rasterio
import yaml

ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text())


def _shared(rel: str) -> Path:
    return (ROOT / CFG["data"]["sources"][rel]["file"]).resolve()


def test_shared_input_checksums():
    sums = (_shared("drag_cost").parent.parent / "SHA256SUMS.txt").resolve()
    assert sums.exists(), "SHA256SUMS.txt missing"
    out = subprocess.run(["sha256sum", "-c", str(sums)], cwd=sums.parent,
                         capture_output=True, text=True)
    assert out.returncode == 0, f"checksum mismatch:\n{out.stdout[-2000:]}"


def test_sites_model_copy_matches_shared():
    shared = (ROOT / CFG["data"]["shared"]["site_file"]).resolve()
    s = gpd.read_file(ROOT / CFG["data"]["sources"]["sites"]["file"])
    v = gpd.read_file(shared)
    assert len(s) == len(v) == 7167
    assert list(s["uid"]) == list(v["UID"]), "site order/uids differ from shared file"
    assert (s.geometry.geom_equals(v.geometry)).all(), "locations differ from shared file"
    assert (s["towers"] == v["TWR_N"]).all(), "tower counts differ from TWR_N"
    assert (s["towers_assumed"] == (v["TWR_FILL"] == 1)).all()


def test_site_crs_and_extent():
    s = gpd.read_file(ROOT / CFG["data"]["sources"]["sites"]["file"])
    assert s.crs.to_epsg() == 25832
    assert s["towers"].min() >= 1
    assert s["towers"].sum() == 9284  # from the shared file, verbatim


@pytest.mark.parametrize("rel", ["drag_cost", "slope", "dem"])
def test_raster_grids_align(rel):
    with rasterio.open(_shared("drag_cost")) as dc, rasterio.open(_shared(rel)) as r:
        assert dc.count == 8, "drag cost must have 8 direction bands"
        assert dc.crs == r.crs == rasterio.crs.CRS.from_epsg(25832)
        assert (dc.width, dc.height) == (r.width, r.height)
        assert dc.transform == r.transform


def test_drag_cost_band_symmetry_and_zeros():
    """Cardinal bands carry the flat-cost minimum; diagonals are sqrt(2) times it; 0 = sea/no-move."""
    with rasterio.open(_shared("drag_cost")) as dc:
        a = dc.read()
    flat_cardinal = a[0][a[0] > 0].min()
    flat_diag = a[1][a[1] > 0].min()
    assert flat_diag == round(flat_cardinal * np.sqrt(2))
    # land cells: every band > 0 where the DEM has data
    with rasterio.open(_shared("dem")) as dem:
        d = dem.read(1)
    # zero = no move: sea/nodata cells, ~45-102 directional cells of offshore islets and
    # cliff faces (one-way barriers; counts differ per band). A broken band would zero
    # millions of interior cells, so a small counted allowance is a safe regression tripwire.
    for k in range(8):
        zero_elev = d[(a[k] == 0) & (d != dem.nodata)]
        inland = int((zero_elev > 0.8).sum())
        assert inland <= 150, f"band {k+1}: {inland} zero-cost cells inland"


def test_sites_inside_dem():
    s = gpd.read_file(ROOT / CFG["data"]["sources"]["sites"]["file"])
    with rasterio.open(_shared("dem")) as r:
        from rasterio.transform import rowcol
        inside = 0
        for x, y in zip(s.geometry.x, s.geometry.y):
            row, col = rowcol(r.transform, x, y)
            inside += int(0 <= row < r.height and 0 <= col < r.width)
    assert inside == len(s)


def test_lithology_classes():
    lith = gpd.read_file(_shared("lithology"))
    assert len(lith) == 47780
    assert set(lith["BUILDSTONE"].unique()) <= {0, 1}
    assert lith["STONE"].notna().all()


def test_stone_sets_cover_all_sites():
    import pandas as pd
    p = (ROOT / "../data/inputs/stone/site_stone_sets.csv").resolve()
    s = pd.read_csv(p)
    sites = gpd.read_file(ROOT / CFG["data"]["sources"]["sites"]["file"])
    assert len(s) == len(sites) == 7167
    assert set(s["UID"]) == set(sites["uid"])
    assert set(s["Q_SRC"].unique()) <= {"recorded", "fallback", "recorded_unreachable_fallback"}
    valid_classes = set(gpd.read_file(_shared("lithology"))["STONE"].unique())
    used = set()
    for v in s["stone_set"].str.split(";"):
        used.update(x.strip() for x in v)
    assert used <= valid_classes, f"stone classes not in lithology STONE: {used - valid_classes}"
