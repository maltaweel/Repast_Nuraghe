"""D037: reference sea data wiring."""
import math
import numpy as np
import pandas as pd
import yaml
from pathlib import Path
from model import inputs, mechanisms as mech, derived

ROOT = Path(__file__).resolve().parents[1]


def _p():
    return yaml.safe_load(open(ROOT / "data/inputs/params/parameters_headline.yaml"))


def test_reference_sea_faces_only_mode_sea_and_formula_reproduces_reference():
    p = _p(); d = derived.compute(p) if hasattr(derived, "compute") else derived.derive(p)
    ref = pd.read_csv(ROOT / "data/inputs/sea_sets_v15b/headline/sites_haul_sea2kn.csv")
    faces = inputs.load_reference_sea_faces(ROOT / "data/inputs/sea_sets_v15b/headline/sites_haul_sea2kn.csv", set(ref.UID))
    assert set(faces) == set(ref.loc[ref["mode"] == "sea", "UID"])
    assert len(faces) == 47  # D058: v15 (min haul 15); was 46 in sea_sets/ (NID1959300 land -> sea)
    p["transport"]["min_haul_flatm"] = 15  # ADD-2: the floor the v15 tables were built at
    for f in faces.values():
        t = mech.trip_h_sea(p, d, f["C1"], f["L1"], f["C2"], f["L2"], f["sea_km"])
        assert abs(t - f["ref_sea_trip_h"]) < 1e-9


def test_people_sea_file_header_only_gives_no_trips():
    ps = inputs.load_people_sea(ROOT / "data/inputs/sea_sets_v15b/headline/people_sea2kn.csv.gz")
    assert ps == {}


def test_load_faces_replaces_own_sea_rows():
    cfg = inputs.load_config(ROOT / "config.yaml") if hasattr(inputs, "load_config") else None
    if cfg is None:
        import pytest; pytest.skip("no load_config")
    paths = inputs.model_paths(cfg)
    ref = pd.read_csv(paths["sea_sites_csv"])
    land_uid = ref.loc[ref["mode"] == "land", "UID"].iloc[0]
    uids = list(ref.loc[ref["mode"] == "sea", "UID"][:10]) + [land_uid]
    out, src = inputs.load_faces(_p(), paths, uids)
    assert src == "site_faces.parquet[land]+reference_sea"
    for u in uids:
        sea = [f for f in out[u] if f["mode"] == "sea"]
        assert len(sea) == (1 if u != land_uid else 0)
