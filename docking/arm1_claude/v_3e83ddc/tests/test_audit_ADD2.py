"""Spec addendum ADD-2 (supervisor 2026-11-05 12:15): min_haul_flatm 100 -> 15 (flat-m and m) for every run (headline
default via scenarios/spec_addendum.yaml); a row that sets its own value keeps it; the prep scripts use it too."""
import copy
import math

import yaml

from conftest import PARAMS, ROOT
from model import mechanisms as mech
from model import params as mp


def test_on_outcrop_trip_uses_15_in_both_terms(tmp_path):
    p, _ = mp.resolve(PARAMS, ROOT / "scenarios/headline_P10.yaml")
    tr = p["transport"]
    assert tr["min_haul_flatm"] == 15
    # spec addendum 4 L3 (add4.load_per_tonne ON, D065): load_unload_h per crew member counts as 0 in the trip
    lu = 0.0 if p["add4"]["load_per_tonne"] else tr["load_unload_h"]
    want = 15 / tr["drag_speed_ms"] / 3600 + 15 / tr["return_walk_ms"] / 3600 + lu
    assert math.isclose(mech.trip_h_land(p, 0.0, 0.0), want)  # a site on its outcrop: C = L = 0
    assert math.isclose(mech.trip_h_land(p, 10.0, 12.0), want)
    assert mp.load_yaml(PARAMS)["transport"]["min_haul_flatm"] == 100  # data/inputs/ untouched


def test_row_override_wins(tmp_path):
    s = tmp_path / "r.yaml"
    s.write_text(yaml.safe_dump({"name": "r", "overrides": {"transport.min_haul_flatm": 200}}))
    p, _ = mp.resolve(PARAMS, s)
    assert p["transport"]["min_haul_flatm"] == 200
    assert mp.apply_overrides(copy.deepcopy(p), {})["transport"]["min_haul_flatm"] == 200  # re-resolving keeps it


def test_prep_scripts_and_config():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from prep_common import load_config, load_params
    root, cfg = load_config(ROOT / "config.yaml")
    assert load_params(root, cfg)["transport"]["min_haul_flatm"] == 15 == cfg["parameters"]["min_haul_flatm"]
    assert all("haul_flatm" not in ov for ov in (cfg.get("haul_overrides") or {}).values())  # no literal 100
    w3 = yaml.safe_load(open(ROOT / "scenarios/wave3_constants.yaml"))["w3const"]
    assert not {"basket_min_m", "bichrome_min_m", "carry_min_m", "walk_whole_min_m"} & set(w3)
