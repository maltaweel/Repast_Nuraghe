"""Results are byte-identical for 1, 3 and 4 MPI ranks (spatial partition, ghosts, all-to-all exchanges).
Addendum 2026-11-07j: help parts are tasks of the helper performed on its own pool in one schedule of all communities
(model/helptime.py), which needs one process (as tracks, networks and the wave-3 switches, D039); the multi-rank check
runs the headline with cooperation.requests=false, and a help run on several ranks is refused."""
import subprocess

import pytest
import yaml

from conftest import PARAMS, PY, ROOT
from test_model_determinism import _same


def _run(cfg, out, scen, n):
    cmd = ["mpirun", "--allow-run-as-root", "--oversubscribe", "-n", str(n), PY, "-m", "model.run", "--config",
           str(cfg), "--params", str(PARAMS), "--scenario", str(scen), "--seeds", "1", "2", "--out", str(out)]
    return subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, text=True)


def _no_help(tmp_path):
    p = tmp_path / "headline_no_requests.yaml"
    p.write_text(yaml.safe_dump({"name": "headline_no_requests", "overrides": {"cooperation.requests": False}}))
    return p.with_suffix("")  # model.params.find_scenario appends .yaml (an absolute name is used as is)


def test_one_vs_four_ranks(fixture_cfg, tmp_path):
    scen = _no_help(tmp_path)
    _run(fixture_cfg, tmp_path / "r1", scen, 1)
    _run(fixture_cfg, tmp_path / "r4", scen, 4)
    _same(tmp_path / "r1", tmp_path / "r4")


def test_one_vs_three_ranks(fixture_cfg, tmp_path):
    scen = _no_help(tmp_path)
    _run(fixture_cfg, tmp_path / "r1", scen, 1)
    _run(fixture_cfg, tmp_path / "r3", scen, 3)
    _same(tmp_path / "r1", tmp_path / "r3")


def test_help_run_needs_one_process(fixture_cfg, tmp_path):
    with pytest.raises(subprocess.CalledProcessError) as e:
        _run(fixture_cfg, tmp_path / "r2", ROOT / "scenarios/headline_P10", 2)
    assert "addendum j" in e.value.stderr
