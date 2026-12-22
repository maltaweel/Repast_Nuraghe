"""Engine B determinism: same seed -> identical files; seed-parallel (2 processes) = one process; the engine-A
command of scripts/run_seeds_parallel.py is unchanged by the --engine option."""
import filecmp
import subprocess
import sys
import types

import geopandas as gpd
import pytest
import yaml

from engineb_helpers import PARAMS, PY, ROOT

SUB = None


def subset_scen(tmp_path, overrides, name):
    global SUB
    if SUB is None:
        g = gpd.read_file(ROOT / "data/nurnet_nuraghi_7167_v2.gpkg", layer="sites", ignore_geometry=True)
        SUB = list(g["UID"][::40]) + list(g["UID"][g["TWR_N"] >= 4][:10])
    s = {"name": name, "run_id": name, "cell": None, "family": "daybased_cooperation", "scenario": name,
         "overrides": {"engine": "daybased", **overrides}, "sea_tables": "", "sites": SUB}
    path = tmp_path / f"{name}.yaml"
    path.write_text(yaml.safe_dump(s, sort_keys=False))
    return path


def run_b(scen, out, seeds=(1, 2)):
    subprocess.check_call([PY, "-m", "model_b.run", "--config", "config.yaml", "--params", str(PARAMS),
                           "--scenario-yaml", str(scen), "--seeds", str(seeds[0]), str(seeds[1]), "--out", str(out)],
                          cwd=ROOT)


@pytest.mark.parametrize("ov", [{"daybased.p_coop": 0.5},
                                {"daybased.inter_site_help": True, "time.phase_frac": 0.2}])
def test_same_seed_identical(tmp_path, ov):
    scen = subset_scen(tmp_path, ov, "det")
    run_b(scen, tmp_path / "a")
    run_b(scen, tmp_path / "b")
    for s in (1, 2):
        for f in ("sites_b.csv", "island_b.json"):
            assert filecmp.cmp(tmp_path / "a" / f"seed_00{s}" / f, tmp_path / "b" / f"seed_00{s}" / f, shallow=False)
    assert filecmp.cmp(tmp_path / "a/signature.json", tmp_path / "b/signature.json", shallow=False)


def test_seed_parallel_equals_one_process(tmp_path):
    scen = subset_scen(tmp_path, {"daybased.p_coop": 1, "daybased.inter_site_help": True}, "par")
    for procs, d in ((1, "one"), (2, "two")):
        subprocess.check_call([PY, "scripts/run_seeds_parallel.py", "--engine", "b", "--procs", str(procs),
                               "--seeds", "1", "3", "--scenario", str(scen), "--out", str(tmp_path / d)], cwd=ROOT,
                              stdout=subprocess.DEVNULL)
    for s in (1, 2, 3):
        for f in ("sites_b.csv", "island_b.json"):
            assert filecmp.cmp(tmp_path / "one" / f"seed_00{s}" / f, tmp_path / "two" / f"seed_00{s}" / f,
                               shallow=False)
    # and equal to a direct one-process run
    run_b(scen, tmp_path / "direct", (1, 3))
    for s in (1, 2, 3):
        assert filecmp.cmp(tmp_path / "one" / f"seed_00{s}/sites_b.csv", tmp_path / "direct" / f"seed_00{s}/sites_b.csv",
                           shallow=False)


def test_engine_a_command_unchanged(monkeypatch, tmp_path):
    """--engine absent: the worker command is the original engine-A command, byte for byte."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import run_seeds_parallel as rsp
    seen = []

    class P:
        def __init__(self, cmd, **kw):
            seen.append(cmd)

        def wait(self):
            return 0

    monkeypatch.setattr(rsp.subprocess, "Popen", P)
    # the version probe of the run record (D053/D054) is not a worker command
    monkeypatch.setattr(rsp.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=""))
    monkeypatch.setattr(sys, "argv", ["x", "--procs", "1", "--seeds", "1", "1", "--scenario", "headline_P10",
                                      "--out", str(tmp_path)])
    with pytest.raises(SystemExit):
        rsp.main()
    py = sys.executable  # D054: workers use the runner's own interpreter
    want = (f'{py} -c "import resource,runpy,sys; sys.argv=[\'model.run\']+sys.argv[1:]; '
            f'import atexit; atexit.register(lambda: print(\'PEAK_RSS_KB\', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)); '
            f'runpy.run_module(\'model.run\', run_name=\'__main__\')" '
            f'--config config.yaml --params data/inputs/params/parameters_headline.yaml --scenario headline_P10 '
            f'--seeds 1 1 --out {tmp_path} --tag w0')
    assert seen == [["/usr/bin/env", "bash", "-c", want]]
    j = (tmp_path / "parallel_run.json").read_text()
    assert '"engine"' not in j
