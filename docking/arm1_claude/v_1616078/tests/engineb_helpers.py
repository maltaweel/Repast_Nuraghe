"""Shared helpers for tests/test_engineb_*.py."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PARAMS = ROOT / "data/inputs/params/parameters_headline.yaml"
PY = sys.executable  # the interpreter running the tests (.venv313, D054)


def scen_file(tmp_path, overrides, name="t", family="daybased_cooperation", sea_tables=""):
    ov = {"engine": "daybased", **overrides}
    s = {"name": name, "run_id": name, "cell": None, "family": family, "scenario": name, "overrides": ov,
         "sea_tables": sea_tables}
    path = Path(tmp_path) / f"{name}.yaml"
    path.write_text(yaml.safe_dump(s, sort_keys=False))
    return path


def resolve(tmp_path, overrides=None, **kw):
    from model_b import params
    return params.resolve(PARAMS, scen_file(tmp_path, overrides or {}, **kw))


def synthetic_spec(n, trip=1.0, pool_q=0.0, pull=100.0, towers=1):
    """A spec frame for IslandB with fixed trips and a pool made of q only."""
    return pd.DataFrame({"UID": [f"NID{1000 + i}" for i in range(n)], "mf": 1.0, "target_t": 1350.0 * towers,
                         "oxen": False, "pull": pull, "sea": False, "q": pool_q, "dr": 0.0, "build": 0.0,
                         "lift_fixed": 0.0, "lift_pp": 0.0, "hoist_m": 0.0,
                         "trip": trip if np.ndim(trip) else [trip] * n, "mu": 0.3})


def synthetic_sites(n, towers=1):
    return pd.DataFrame({"UID": [f"NID{1000 + i}" for i in range(n)], "TYPE": "Nuraghe (generico)",
                         "TWR_N": towers, "x": np.arange(n) * 1000.0, "y": 0.0})
