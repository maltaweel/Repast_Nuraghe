"""Parameters come only from the YAML; scenario overrides and the run signature."""
from pathlib import Path

import pytest

from conftest import PARAMS, ROOT
from model import params


def test_scenario_override(tmp_path):
    s = tmp_path / "s.yaml"
    s.write_text("name: t\noverrides:\n  cooperation.max_asks: 1\n")
    p, scen = params.resolve(PARAMS, s)
    assert p["cooperation"]["max_asks"] == 1
    with pytest.raises(KeyError):
        (tmp_path / "b.yaml").write_text("overrides:\n  cooperation.nope: 1\n")
        params.resolve(PARAMS, tmp_path / "b.yaml")


def test_signature_changes_with_params():
    p, s = params.resolve(PARAMS, ROOT / "scenarios/headline_P10.yaml")
    a = params.run_signature(p, s, {"x": "1"})
    p["cooperation"]["max_asks"] = 2
    assert params.run_signature(p, s, {"x": "1"}) != a
    assert len(a) == 12


def test_no_parameter_literals_in_model():
    """Crude guard against hard-coding: distinctive parameter values must not appear as literals in model/."""
    src = "\n".join(f.read_text() for f in (ROOT / "model").glob("*.py"))
    for lit in ["0.27", "1.39", "11.1", "0.37", "1350", "2386", "0.85", "0.15", "10000", "131.2", "40.95",
                "78.9", "0.38", "4242", "99991", "300000", "0.4 ", "200.0", "0.25"]:
        assert lit not in src, lit
