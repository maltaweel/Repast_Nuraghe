"""D086 (OP261): the run signature encodes the code version; two code versions give different signatures."""
import shutil
from pathlib import Path

import pytest

from model import params as pa
from model_b import params as pb

ROOT = Path(__file__).resolve().parents[1]
P, S, H = {"a": 1}, {"name": "x"}, {"in": "0"}


@pytest.mark.parametrize("mod, pkg", [(pa, "model"), (pb, "model_b")])
def test_two_code_versions_give_different_signatures(tmp_path, mod, pkg):
    v1 = tmp_path / "v1"
    shutil.copytree(ROOT / pkg, v1, ignore=shutil.ignore_patterns("__pycache__"))
    v2 = tmp_path / "v2"
    shutil.copytree(v1, v2)
    f = v2 / "sim.py"
    f.write_text(f.read_text() + "\n# one changed line\n")
    c1, c2 = mod.code_version(v1), mod.code_version(v2)
    assert c1 != c2
    assert mod.run_signature(P, S, H, c1) != mod.run_signature(P, S, H, c2)
    # same code, same inputs -> same signature (the signature stays a reproducibility key)
    assert mod.code_version(v1) == c1 == mod.code_version(ROOT / pkg)
    assert mod.run_signature(P, S, H, c1) == mod.run_signature(P, S, H, mod.code_version(v1))


@pytest.mark.parametrize("mod", [pa, pb])
def test_default_signature_uses_the_installed_code(mod):
    assert mod.run_signature(P, S, H) == mod.run_signature(P, S, H, mod.code_version())


def test_pycache_does_not_change_the_code_version(tmp_path):
    v = tmp_path / "m"
    shutil.copytree(ROOT / "model", v, ignore=shutil.ignore_patterns("__pycache__"))
    c = pa.code_version(v)
    (v / "__pycache__").mkdir()
    (v / "__pycache__" / "x.py").write_text("x = 1\n")
    assert pa.code_version(v) == c
