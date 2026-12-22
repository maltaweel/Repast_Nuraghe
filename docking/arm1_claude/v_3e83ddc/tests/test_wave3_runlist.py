"""Wave 3 (D049): run-list keys of SCENARIOS.md sections 8-18 resolve, are validated and reach the parameters."""
import sys

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import runlist as RL  # noqa: E402

W3_FAMILIES = {"stage_rates", "construction", "demography", "build_order", "extra_masonry", "haul_variant",
               "maintenance", "master_masons", "food", "levy", "single_site"}


@pytest.fixture(scope="module")
def cells():
    return RL.all_cells()


def test_every_engine_a_cell_is_ready(cells):
    model = [a for a in cells if a["klass"] != "prep"]
    assert len(model) == 640 and all(a["klass"] == "ready" for a in model)  # waves 1-3 + engine B (D050)
    w3 = [a for a in model if a["family"] in W3_FAMILIES or (a["p"] or {}).get("switch")]
    assert len(w3) == 127 and all(a["klass"] == "ready" for a in w3)
    for a in w3:  # every override reaches the resolved parameters (a dict may gain a sub-key set by another key)
        for k, v in a["overrides"].items():
            got = RL._get(a["p"], k)
            assert (v.items() <= got.items()) if isinstance(v, dict) else got == v, (a["run_id"], k)


def test_key_semantics(cells):
    by = {(a["run_id"], a["cell"]): a for a in cells}
    p = by[("R285", "")]["p"]
    assert p["switch"]["lift_graded"] == {"mode": "rate", "lift_ref_kg": 2500}
    p = by[("R022", "")]["p"]
    assert p["switch"]["masons"]["regions"] == "tribes" and p["switch"]["masons"]["pool0"] == 50
    p = by[("R288", "")]["p"]
    assert p["ramp"]["earth_density_kg_m3"] == 1500 and p["ramp"]["dig_ph_m3"] == 4.2
    p = by[("R245", "single_site_lift_spiralfull_crew20")]["p"]
    assert p["stages"]["lift_override"] == "stair" and p["switch"]["lift_ramp"]["h_m"] == 14.0
    assert p["work_party"]["builders_fixed"] == 20 and by[("R245", "single_site_lift_spiralfull_crew20")]["sites"] \
        == ["NID0529600"]
    p = by[("R008", "")]["p"]
    assert p["time"]["phase_frac"] is None and p["time"]["start_rate_used"] is False
    assert p["switch"]["demog"] == {"r": 0.0035, "span_seasons": 550}
    assert "ramp" not in by[("R013", "")]["p"] and "w3const" in by[("R013", "")]["p"]


def test_bad_switch_values_refused():
    p = {}
    assert RL.switch_problem("lift_graded", {"mode": "fast"}, p)
    assert RL.switch_problem("fill", {"g": 0.3}, p)
    assert RL.switch_problem("phase_order", {"rule": "random"}, p)
    assert RL.switch_problem("haul_profile", {"wet": {"mu": 0.2, "moves": "c02", "mode": "all"}}, p)
    assert RL.switch_problem("masons", {"pool0": 1, "per_new": 1, "vault_share": 0.5, "need": "all",
                                       "exempt_types": []}, p)
    assert RL.switch_problem("food_cap", {"catchment_file": "food/site_food_r9.csv"}, p)
    assert RL.switch_problem("bichrome", {"b": 0.05}, p) is None
    row = {"run_id": "X", "family": "construction", "scenario": "x", "sea_tables":
           "data/inputs/sea_sets/headline/sites_haul_sea2kn.csv", "overrides": ""}
    a = RL.analyse(row, "", [("switch.teleport", {"on": True})])
    assert a["klass"] == "refused"
    a = RL.analyse(row, "", [("stages.lift_override", "crane")])
    assert a["klass"] == "refused"
    a = RL.analyse(row, "", [("switch.demog", {"r": 0.01, "span_seasons": 10})])  # demog needs the unphased start
    assert a["klass"] == "refused"


def test_engine_b_rows_dispatch(cells):
    """D050 (model_b/RUNLIST_INTEGRATION.md): the 87 engine=daybased cells are ready, resolved by model_b.params,
    written exactly as model_b.rows.daybased_rows(), and run with run_seeds_parallel.py --engine b."""
    from model_b.rows import daybased_rows
    ref = {r["name"]: r for r in daybased_rows()}
    b = [a for a in cells if a.get("engine") == "b"]
    assert len(b) == 87 and all(a["klass"] == "ready" and "daybased" in a["p"] for a in b)
    for a in b:
        s = RL.scenario_dict(a)
        assert s == ref[RL.cell_name(a)]
    by = {(a["run_id"], a["cell"]): a for a in cells}
    assert by[("R072", "")]["p"]["sea"]["sea_kn"] == 5 and by[("R056", "")]["p"]["sea"]["sea_kn"] is None
    assert RL.scenario_dict(by[("R056", "")])["sea_tables"] == ""
    # auto_procs (engine B): MEM_BUDGET_MB // (900 MB with inter-site help, else 400 MB), capped at MAX_PROCS
    # (D067 budget, D071 cap of 6 per row; D039: results do not depend on the process count)
    for rid in ("R064", "R056"):
        pb = by[(rid, "")]["p"]
        est = 900.0 if pb["daybased"].get("inter_site_help") else 400.0
        assert RL.auto_procs(pb) == max(1, min(RL.MAX_PROCS, int(RL.MEM_BUDGET_MB // est)))
    a = by[("R002", "")]  # engine A unchanged: no engine key, headline p
    assert a.get("engine") is None and "daybased" not in a["p"]
    row = {"run_id": "X", "family": "daybased_parameter_ends", "scenario": "x", "sea_tables": "", "overrides": ""}
    assert RL.analyse(row, "", [("engine", "daybased"), ("daybased.nope", 1)])["klass"] == "refused"
    assert RL.analyse(row, "", [("engine", "daybased"), ("sea.sea_kn", 5)])["klass"] == "refused"  # no sea table
