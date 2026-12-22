"""Shared helpers for the scripts/prep_*.py preprocessing (config, parameters, grid, masks).

All paths come from config.yaml (relative to the project root); all parameter values come from
data/inputs/params/parameters_headline.yaml (config key inputs.params_yaml). Nothing numeric that
belongs to the parameter file is hard-coded here.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import yaml

# Direction k (1..8) -> (drow, dcol): N, NE, E, SE, S, SW, W, NW (same as compute_haul.py)
DR = np.array([0, -1, -1, 0, 1, 1, 1, 0, -1], dtype=np.int64)
DC = np.array([0, 0, 1, 1, 1, 0, -1, -1, -1], dtype=np.int64)
DIAG = np.array([False, False, True, False, True, False, True, False, True])


def load_config(path="config.yaml"):
    path = Path(path).resolve()
    cfg = yaml.safe_load(open(path))
    return path.parent, cfg


def load_params(root, cfg):
    """The parameter file with the spec addenda (OP085 ADD-1 / ADD-2, scenarios/spec_addendum.yaml) applied, as the
    model resolves it (model.params.apply_overrides); a resolved file (runlist's params_resolved.yaml) is kept."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from model import params as mparams
    return mparams.apply_overrides(yaml.safe_load(open(root / cfg["inputs"]["params_yaml"])), {})


def p_in(root, cfg, key):
    return root / cfg["inputs"][key]


def p_out(root, cfg, key):
    p = root / cfg["outputs"][key]
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def step_lengths(cell):
    """Step length in metres per direction k (index 0 unused); diagonal = cell * sqrt(2) (D026)."""
    return np.array([0.0] + [cell * math.sqrt(2) if DIAG[k] else cell for k in range(1, 9)])


def drag_cost_bands(dem, nodata, mu, cell):
    """8-band drag cost by the parameter file's drag_cost_formula.

    cost(u -> v) = rint(max(0.5, |mu + t| / mu) * d), t = clip(dz / d, -1, 1), dz = z(v) - z(u),
    d = cell (orthogonal) or cell*sqrt(2) (diagonal). Computed in float32 with round-half-even:
    this is the arithmetic that reproduces the supplied mu 0.3 raster exactly (checked island-wide by
    prep_cost.py). 0 = no move (either cell nodata or the neighbour is off the grid). Returns uint16.
    """
    H, W = dem.shape
    z = dem.astype(np.float32)
    ok = dem != nodata
    out = np.zeros((8, H, W), dtype=np.uint16)
    mu32 = np.float32(mu)
    half = np.float32(0.5)
    for k in range(1, 9):
        d = np.float32(cell * math.sqrt(2) if DIAG[k] else cell)
        dr, dc = int(DR[k]), int(DC[k])
        r0, r1 = max(0, -dr), H - max(0, dr)
        c0, c1 = max(0, -dc), W - max(0, dc)
        a = z[r0:r1, c0:c1]
        b = z[r0 + dr:r1 + dr, c0 + dc:c1 + dc]
        t = np.clip((b - a) / d, np.float32(-1), np.float32(1))
        v = np.rint(np.maximum(half, np.abs(mu32 + t) / mu32) * d)
        m = ok[r0:r1, c0:c1] & ok[r0 + dr:r1 + dr, c0 + dc:c1 + dc]
        band = np.zeros((H, W), dtype=np.uint16)
        band[r0:r1, c0:c1] = np.where(m, v, 0).astype(np.uint16)
        out[k - 1] = band
    return out


def land_sea(dem, nodata):
    """Supervisor rule: land = elevation > 0; sea = nodata or elevation <= 0 (DEM only)."""
    land = (dem != nodata) & (dem > 0)
    return land, ~land
