"""D067 / spec addendum 6 E1: ADD-4 L3 (loading per tonne) and L2 apply only to rows with per-site tech rules.
Tower-formula rows (stages.tech_rules = none) keep the tower-formula trip with load_unload_h per crew member,
unless the row sets the add4 flag itself."""
import yaml
from pathlib import Path

from model import mechanisms as mech
from model import params as mp

ROOT = Path(__file__).resolve().parents[1]
TB = {"stages.tech_rules": None, "work_party.builders_rule": "tower_formula", "work_party.population_ceiling": None}


def _p(ov):
    return mp.apply_overrides(yaml.safe_load(open(ROOT / "data/inputs/params/parameters_headline.yaml")), ov)


def test_headline_rows_keep_L2_L3():
    p = _p({})
    assert p["add4"]["load_per_tonne"] and p["add4"]["bedrock_everywhere"]
    assert mech.load_unload_h(p) == 0.0 and mech.load_rate(p) > 0


def test_tower_formula_rows_keep_per_crew_loading():
    p = _p(dict(TB))
    assert mp.is_tower_base(p)
    assert not p["add4"]["load_per_tonne"] and not p["add4"]["bedrock_everywhere"]
    assert mech.load_unload_h(p) == p["transport"]["load_unload_h"] > 0
    assert mech.load_rate(p) == 0


def test_tower_formula_row_may_set_the_flag_itself():
    p = _p({**TB, "add4.load_per_tonne": True})
    assert p["add4"]["load_per_tonne"] and mech.load_unload_h(p) == 0.0
