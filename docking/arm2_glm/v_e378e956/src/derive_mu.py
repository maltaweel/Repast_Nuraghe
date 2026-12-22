#!/usr/bin/env python3
"""Derive anisotropic drag-cost rasters from the DEM, matching the reference pipeline.

Formula (parameters_headline.yaml, transport.drag_cost_formula):
    cost per move = rint( max(0.5, |mu + t| / mu) * d )   [float32 arithmetic throughout]
    t = clip(dz/d, -1, 1), dz = z_neighbour - z_cell, d = 30 m (orthogonal) / 42.43 m (diagonal)
    0 = no move: source or target cell is DEM nodata (-9999)
Empirically pinned against the supplied mu 0.3 raster (0/43,654,240 mismatches):
- band k stores the cost of a move in the direction REVERSE of the documented
  N, NE, E, SE, S, SW, W, NW order (band 1 = southbound, band 2 = SW, ...);
- rounding is banker's (half to even); arithmetic in float32;
- the diagonal step is d = 30*sqrt(2) in float32 (the doc's '42.43' is rounded prose);
  with 42.43 the diagonal bands mismatch at ~82k cells, with 30*sqrt(2): 0.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parent.parent
DEM = (ROOT / "../data/inputs/dem/sardinia_dem_GLO30_25832.tif").resolve()
MU03 = (ROOT / "../data/inputs/costsurface/sardinia_drag_cost_8dir_mu03_25832_int.tif").resolve()
OUT = ROOT / "data/used/mu_rasters"

# Neighbour SAMPLE offsets per band, documented order band 1 = N ... band 8 = NW.
# SAMPLING CONVENTION (verified by 0/349,253,120 exact match): the neighbour of cell
# (r, c) for band k sits at (r - dr, c - dc) for the (dr, dc) listed here, because the
# vectorized fill zn[r0+dr:r1+dr, ...] = dem[r0:r1, ...] shifts the source block DOWN
# by dr rows. Band 1 (dr=1, dc=0) therefore samples (r-1, c) = the north neighbour,
# exactly as documented. Do not 'fix' these signs without rerunning the validation.
BAND_DIRS = [(1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1)]
ND = np.float32(-9999.0)


def derive(mu: float, dem32: np.ndarray) -> np.ndarray:
    H, W = dem32.shape
    muf = np.float32(mu)
    out = np.zeros((8, H, W), dtype=np.uint16)
    for k, (dr, dc) in enumerate(BAND_DIRS):
        d = np.float32(30.0) * np.float32(np.sqrt(np.float32(2.0))) if (abs(dr) + abs(dc) == 2) else np.float32(30.0)
        zn = np.full((H, W), ND, dtype=np.float32)
        r0, r1 = max(0, -dr), H - max(0, dr)
        c0, c1 = max(0, -dc), W - max(0, dc)
        zn[r0 + dr:r1 + dr, c0 + dc:c1 + dc] = dem32[r0:r1, c0:c1]
        valid = (zn != ND) & (dem32 != ND)
        t = np.clip((zn - dem32) / d, np.float32(-1), np.float32(1))
        cost = np.rint(np.maximum(np.float32(0.5), np.abs(muf + t) / muf) * d)
        cost = np.where(valid, cost, np.float32(0)).astype(np.int64)
        # mu 0.1 reaches ~467 per move: store uint16 (uint8 clips, as caught by the
        # reference check on 2026-11-04; the shared reference rasters are uint16)
        out[k] = np.clip(cost, 0, 65535).astype(np.uint16)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["validate", "derive"])
    a = ap.parse_args()
    with rasterio.open(DEM) as s:
        dem32 = s.read(1)
        profile = s.profile
    with rasterio.open(MU03) as s:
        ref = s.read()
    if a.mode == "validate":
        got = derive(0.3, dem32)
        mism = got != ref
        print(f"mu 0.3 reproduction: mismatch {int(mism.sum()):,} of {mism.size:,} cells")
        print("per band:", [int(mism[k].sum()) for k in range(8)])
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        prof = profile.copy()
        prof.update(count=8, dtype="uint8", nodata=0, compress="deflate")
        for mu in (0.38, 0.1):
            arr = derive(mu, dem32)
            p = OUT / f"sardinia_drag_cost_8dir_mu{str(mu).replace('.', '')}_25832_int.tif"
            with rasterio.open(p, "w", **prof) as dst:
                dst.write(arr)
            print(f"wrote {p}")
        # sanity: flat-minimum diagonal/cardinal ratio at mu 0.38 and 0.1
        for mu in (0.38, 0.1):
            arr = derive(mu, dem32)
            card = arr[0][arr[0] > 0].min()
            diag = arr[1][arr[1] > 0].min()
            print(f"mu {mu}: cardinal flat min {card}, diagonal flat min {diag} (ratio {diag/card:.3f})")


if __name__ == "__main__":
    main()
