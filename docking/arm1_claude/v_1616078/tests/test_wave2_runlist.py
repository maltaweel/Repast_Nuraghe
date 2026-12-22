"""Wave 2 (D044): scripts/runlist.py recognises the keys of SCENARIOS.md sections 3, 4 and 7, so the rule-set,
factorial, help-mode and network rows are supported; the headline resolves without any wave-2 section."""
import copy
import sys

import pytest

from conftest import PARAMS, ROOT, SCEN

sys.path.insert(0, str(ROOT / "scripts"))
import runlist as RL  # noqa: E402

from model import params  # noqa: E402

WAVE2 = ("help_mode", "alliance_rules", "alliance_factorial", "pre_networks", "pre_networks_grid")


@pytest.fixture(scope="module")
def cells():
    return RL.all_cells()


def test_wave2_cells_ready(cells):
    w2 = [a for a in cells if a["family"] in WAVE2]
    assert len(w2) == 310
    bad = [(a["run_id"], a["cell"], RL.reason_of(a)) for a in w2 if a["klass"] != "ready"]
    assert not bad, bad[:5]
    for a in w2:  # every override is applied to the resolved parameters
        for k, v in a["overrides"].items():
            assert RL._get(a["p"], k) == v, (a["run_id"], k)


def test_key_semantics(cells):
    by = {(a["run_id"], a["cell"]): a for a in cells}
    a = by[("R046", "")]
    assert params.is_tower_base(a["p"]) and a["p"]["cooperation"]["fixed_quarry_face"] == 0
    assert a["p"]["tower_base"]["builders_clamp"] == [50, 200]
    a = by[("R029", "")]
    n = a["p"]["networks"]
    assert n["on"] is True and n["stone"] == {"groups": "G133_tribe", "shape": "kmesh4"}
    assert n["move"] == {"groups": "G20_system", "shape": "chain"} and n["build"]["shape"] == "hub"
    assert by[("R043", "")]["p"]["networks"]["all"] is None
    assert by[("R443", "A5_full_R20000m_b1.0_track5.0")]["p"]["cooperation"]["R_m"] == 20000


def test_bad_network_values_refused():
    assert RL._network_key_problem("networks.all.shape", "ring")
    assert RL._network_key_problem("networks.all.groups", "G7")
    assert RL._network_key_problem("networks.reach", 5)
    assert RL._network_key_problem("networks.foo", 1)
    assert RL._network_key_problem("networks.all.shape", "kmesh8") is None


def test_headline_has_no_wave2_sections():
    p, _ = params.resolve(PARAMS, SCEN)
    assert "tower_base" not in p and "networks" not in p and not params.is_tower_base(p)
    p0 = params.load_yaml(PARAMS)
    # the spec addenda (OP085 ADD-1) are the only section added to the headline file
    want = copy.deepcopy(p0)
    want.update(copy.deepcopy(params.load_yaml(params.SPEC_ADDENDUM)))
    for k, v in want["addendum"]["replaces"].items():  # ADD-2: new defaults of existing keys
        params._set_dotted(want, k, v)
    assert params.apply_overrides(copy.deepcopy(p0), {}) == want
