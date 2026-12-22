"""Same seed -> identical output; different seeds -> different output."""
import filecmp
import subprocess

from conftest import PARAMS, PY, ROOT


def _run(cfg, out, seeds=(1, 2), n=None):
    cmd = [PY, "-m", "model.run", "--config", str(cfg), "--params", str(PARAMS), "--scenario", "headline_P10",
           "--seeds", str(seeds[0]), str(seeds[1]), "--out", str(out)]
    if n:
        cmd = ["mpirun", "--allow-run-as-root", "--oversubscribe", "-n", str(n)] + cmd
    subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True)


def _same(a, b):
    for sub in ["seed_001", "seed_002"]:
        names = ["sites.csv", "helpers.csv", "trust.csv", "island.json"]
        m, mm, err = filecmp.cmpfiles(a / sub, b / sub, names, shallow=False)
        assert m == names, (mm, err)
    assert filecmp.cmp(a / "signature.json", b / "signature.json", shallow=False)


def test_same_seed_identical(fixture_cfg, tmp_path):
    _run(fixture_cfg, tmp_path / "a")
    _run(fixture_cfg, tmp_path / "b")
    _same(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "a/seed_001/sites.csv").read_bytes() != (tmp_path / "a/seed_002/sites.csv").read_bytes()
