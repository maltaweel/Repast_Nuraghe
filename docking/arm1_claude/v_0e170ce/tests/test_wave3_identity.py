"""Wave 3 (D049): the switch code path reproduces the headline when the switch has no effect, and the headline
parameters never gain wave-3 sections (byte-identity of the headline is checked on the island, DECISION_LOG D049)."""
import copy

from test_wave3_helpers import headline_model, run, w3_model

from conftest import PARAMS, SCEN
from model import params

COLS = ("mh_quarry", "mh_dress", "mh_transport", "mh_build", "mh_lift", "mh_setup", "mh_split", "mh_helper_walk",
        "mh_total", "mh_own", "mh_by_helpers", "mh_given", "start_season", "finish_season", "builders", "cohort",
        "n_help_received", "skill_quarry", "skill_dress", "skill_build")


def _rows(res):
    return [{k: r[k] for k in COLS} for r in res[0]]


def test_headline_has_no_wave3_sections():
    p, _ = params.resolve(PARAMS, SCEN)
    assert not ({"switch", "w3const", "ramp"} & set(p)) and "lift_override" not in p["stages"]
    p0 = params.load_yaml(PARAMS)
    # the spec addenda (OP085 ADD-1) are the only section added to the headline file
    want = copy.deepcopy(p0)
    want.update(copy.deepcopy(params.load_yaml(params.SPEC_ADDENDUM)))
    for k, v in want["addendum"]["replaces"].items():  # ADD-2: new defaults of existing keys
        params._set_dotted(want, k, v)
    assert params.apply_overrides(copy.deepcopy(p0), {}) == want
    assert params.wave3_sections({}) == [] and params.wave3_sections({"switch.fill": {"f": 0.3}}) == ["w3const"]
    assert params.wave3_sections({"stages.lift_override": "ramp"}) == ["w3const", "ramp"]
    assert params.wave3_sections({"ramp.earth_density_kg_m3": 1500, "switch.lift_ramp": {}}) == ["w3const", "ramp"]


def test_staged_share_zero_reproduces_the_headline(fixture_cfg):
    """10.1: 's = 0 reproduces the headline cohorts' -- and, through the wave-3 code path, the headline outputs."""
    base = _rows(run(headline_model(fixture_cfg, seed=3)))
    m, *_ = w3_model(fixture_cfg, {"switch.phase_order": {"rule": "staged", "staged_share": 0.0}}, seed=3)
    assert _rows(run(m)) == base


def test_neutral_switch_reproduces_the_headline(fixture_cfg):
    """vault dressing with v = 0 changes no stage, so the whole wave-3 path (tasks, season, finish) equals the
    headline engine bit for bit."""
    base = _rows(run(headline_model(fixture_cfg, seed=2)))
    m, *_ = w3_model(fixture_cfg, {"switch.vault_dress": {"v": 0.0}}, seed=2)
    assert _rows(run(m)) == base
