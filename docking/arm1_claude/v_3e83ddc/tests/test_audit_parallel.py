"""OP085 checks: 1-process vs 2-process seed-parallel runs are identical (2 seeds x 50 sites, real tables), and the
same seed twice gives identical files."""
import filecmp
import subprocess
import sys

import geopandas as gpd
import numpy as np
import yaml

from conftest import ROOT

FILES = ["sites.csv", "helpers.csv", "trust.csv", "island.json", "face_use.csv", "sites_s22.csv", "island_s22.json"]


def _scenario():
    g = gpd.read_file(ROOT / "data/nurnet_nuraghi_7167_v2.gpkg", layer="sites")
    x, y = g.geometry.x.to_numpy(), g.geometry.y.to_numpy()
    i = np.argsort(np.hypot(x - x[5000], y - y[5000]))[:50]  # a compact cluster (neighbours, help)
    path = ROOT / "scenarios/runs/_audit_parallel_50.yaml"
    path.write_text(yaml.safe_dump({"name": "_audit_parallel_50", "overrides": {},
                                    "sites": [str(u) for u in g["UID"].to_numpy()[i]]}))
    return path


def _run(out, procs):
    subprocess.run([sys.executable, str(ROOT / "scripts/run_seeds_parallel.py"), "--procs", str(procs), "--seeds", "1",
                    "2", "--scenario", "runs/_audit_parallel_50", "--out", str(out)], check=True, cwd=ROOT,
                   capture_output=True)


def test_one_vs_two_processes_and_repeat(tmp_path):
    path = _scenario()
    try:
        _run(tmp_path / "p1", 1)
        _run(tmp_path / "p2", 2)
        _run(tmp_path / "p1b", 1)
    finally:
        path.unlink()
    for sub in ("seed_001", "seed_002"):
        for other in ("p2", "p1b"):
            m, mm, err = filecmp.cmpfiles(tmp_path / "p1" / sub, tmp_path / other / sub, FILES, shallow=False)
            assert m == FILES, (other, sub, mm, err)
    assert (tmp_path / "p1/seed_001/sites.csv").read_bytes() != (tmp_path / "p1/seed_002/sites.csv").read_bytes()
