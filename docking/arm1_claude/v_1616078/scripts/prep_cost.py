"""Derived 8-band drag-cost rasters for mu_short (0.38) and mu_long (0.1) (INTERFACE.md A.1, D026).

Formula and mu values come from parameters_headline.yaml (transport.drag_cost_formula, baseline_mu,
mu_short, mu_long); diagonal d = cell * sqrt(2). Check: the same code at baseline_mu reproduces the
supplied mu 0.3 raster on every cell and band of the island (asserted; result written to JSON).

Usage: .venv/bin/python scripts/prep_cost.py [--config config.yaml]
"""
from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np
import rasterio

from prep_common import drag_cost_bands, load_config, load_params, p_in, p_out

BANDS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    args = ap.parse_args()
    root, cfg = load_config(args.config)
    tp = load_params(root, cfg)["transport"]
    t0 = time.time()
    with rasterio.open(p_in(root, cfg, "dem_tif")) as r:
        dem = r.read(1)
        nodata = r.nodata
        prof = r.profile
        cell = r.transform.a
        assert abs(r.transform.a) == abs(r.transform.e)
    with rasterio.open(p_in(root, cfg, "drag_cost_tif")) as r:
        sup = r.read()
        assert r.transform == prof["transform"]

    # Check at baseline mu against the supplied raster, island-wide, all bands.
    c03 = drag_cost_bands(dem, nodata, tp["baseline_mu"], cell)
    diff = c03.astype(np.int32) != sup.astype(np.int32)
    check = {
        "mu": tp["baseline_mu"],
        "cells_compared": int(sup.size),
        "moves_compared_nonzero": int((sup > 0).sum()),
        "mismatches": int(diff.sum()),
        "mismatches_by_band": {b: int(diff[i].sum()) for i, b in enumerate(BANDS)},
        "diag_d_m": cell * 2 ** 0.5,
    }
    print(json.dumps(check))
    assert check["mismatches"] == 0, "formula at baseline mu does not reproduce the supplied raster"
    del c03, diff

    out_prof = prof.copy()
    out_prof.update(count=8, dtype="uint16", nodata=0, compress="deflate", predictor=2, tiled=True,
                    blockxsize=512, blockysize=512)
    stats = {}
    for key, mu in (("cost_mu038_tif", tp["mu_short"]), ("cost_mu01_tif", tp["mu_long"])):
        c = drag_cost_bands(dem, nodata, mu, cell)
        assert ((c > 0) == (sup > 0)).all()  # identical move set
        path = p_out(root, cfg, key)
        with rasterio.open(path, "w", **out_prof) as dst:
            dst.write(c)
            for i, b in enumerate(BANDS):
                dst.set_band_description(i + 1, f"cost into {b} neighbour (flat-metre equivalents, mu={mu})")
            dst.update_tags(drag_cost_formula=tp["drag_cost_formula"], mu=str(mu),
                            diag_d_m=f"{cell * 2 ** 0.5:.6f}", arithmetic="float32, round-half-even",
                            zero="no move")
        nz = c[c > 0]
        stats[key] = {"mu": mu, "min": int(nz.min()), "max": int(nz.max()), "median": float(np.median(nz[::97]))}
        print(key, stats[key], flush=True)
    check["derived"] = stats
    check["runtime_s"] = round(time.time() - t0, 1)
    json.dump(check, open(p_out(root, cfg, "cost_check_json"), "w"), indent=1)
    print(f"done in {check['runtime_s']} s")


if __name__ == "__main__":
    sys.exit(main())
