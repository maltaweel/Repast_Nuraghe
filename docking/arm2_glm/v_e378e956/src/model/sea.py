"""Sea transport (parameters_headline.yaml, sea section, verbatim values).

- Water mask from the DEM: sea = elevation <= 0 or nodata (land = elevation > 0, D-020).
- Boat routing on 90 m blocks (sea_grid_factor 3); a block is water if >= 50% of its
  30 m cells are sea.
- Coastal water band: water blocks within sea_band_m (2,000 m) of land.
- Landings: land cells with z <= beach_max_z_m (10 m) and slope <= beach_max_slope_deg
  (10 deg), within attach_radius_blocks (2 blocks = 180 m) of a water block.
- Sites and quarry faces within coast_band_m (2,000 m) of the coast may use the sea;
  land legs are routed within land_band_m (5,000 m) of the coast.
- Sea leg time: boat_factor x 2 x sea_km x 1000 / (kn x knot_ms) / 3600, where
  boat_factor = crew x boat_pull_kg_per_person / payload_kg = 0.5.
  Land legs: crews at f_person_kgf / mu_short (78.95 kg/person); boat leg: crew =
  ceil(mass / pull_kg_per_person (100 kg/person)).
- A sea option beats land when its per-block man-hours are lower; the site takes the min.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]


def build_sea_layers(p: dict):
    """Water blocks, coastal band, landings. Returns a dict of arrays + metadata."""
    sea = p["sea"]
    with rasterio.open((ROOT / "../data/inputs/dem/sardinia_dem_GLO30_25832.tif").resolve()) as ds:
        dem = ds.read(1)
        transform = ds.transform
        H, W = ds.height, ds.width
        nodata = ds.nodata if ds.nodata is not None else -9999.0
    with rasterio.open((ROOT / "../data/inputs/costsurface/sardinia_slope_deg_25832.tif").resolve()) as ds:
        slope = ds.read(1)

    f = sea["sea_grid_factor"]
    Hb, Wb = H // f, W // f
    sea_cell = (dem <= 0) | (dem == nodata)
    # trim to full blocks
    sea_trim = sea_cell[: Hb * f, : Wb * f].reshape(Hb, f, Wb, f)
    water_frac = sea_trim.mean(axis=(1, 3))
    water = water_frac >= 0.5

    # distance from every block to the nearest LAND block (in blocks)
    dist_to_land = ndimage.distance_transform_edt(water, sampling=(f * 30.0, f * 30.0))
    band = water & (dist_to_land <= sea["sea_band_m"])

    # landings: land cells at z <= 10, slope <= 10 deg, within 2 blocks (180 m) of water
    land_cell = ~sea_cell
    z_ok = (dem > 0) & (dem != nodata) & (dem <= sea["beach_max_z_m"])
    slope_ok = (slope >= 0) & (slope <= sea["beach_max_slope_deg"]) & (slope != nodata)
    cand = land_cell & z_ok & slope_ok
    # distance (in blocks) from candidate land cells to nearest water block
    cell_water = sea_cell  # 30 m water
    dist_c = ndimage.distance_transform_edt(~cell_water, sampling=(30.0, 30.0))
    cand = cand & (dist_c <= sea["attach_radius_blocks"] * 30.0)
    cand_block = cand[: Hb * f, : Wb * f].reshape(Hb, f, Wb, f).any(axis=(1, 3))

    return dict(dem=dem, slope=slope, transform=transform, H=H, W=W, f=f,
                water=water, band=band, dist_to_land=dist_to_land,
                landings_cell=cand, landings_block=cand_block)


def sea_km_between(b1: tuple[int, int], b2: tuple[int, int], band: np.ndarray) -> float:
    """Shortest water path length (km) between two blocks inside the coastal band
    (8-connected, block step = 90 m / 127.3 m). Pure-Python Dijkstra; band is small."""
    import heapq
    Hb, Wb = band.shape
    start, goal = b1, b2
    if start == goal:
        return 0.0
    dist = {start: 0.0}
    heap = [(0.0, start)]
    while heap:
        d, x = heapq.heappop(heap)
        if x == goal:
            return d / 1000.0
        if d > dist.get(x, np.inf):
            continue
        xr, xc = divmod(x, Wb)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                yr, yc = xr + dr, xc + dc
                if not (0 <= yr < Hb and 0 <= yc < Wb) or not band[yr, yc]:
                    continue
                step = 90.0 * np.hypot(dr, dc)
                nd = d + step
                if nd < dist.get(yr * Wb + yc, np.inf):
                    dist[yr * Wb + yc] = nd
                    heapq.heappush(heap, (nd, yr * Wb + yc))
    return float("nan")  # no water path
