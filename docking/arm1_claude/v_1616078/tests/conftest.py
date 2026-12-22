import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

PARAMS = ROOT / "data/inputs/params/parameters_headline.yaml"
SCEN = ROOT / "scenarios/headline_P10.yaml"
PY = sys.executable  # OP085: the interpreter running pytest (.venv313), never .venv


@pytest.fixture(scope="session")
def pd_():
    from model import derived, params
    p, s = params.resolve(PARAMS, SCEN)
    return p, derived.compute(p)


@pytest.fixture(scope="session")
def fixture_cfg(tmp_path_factory):
    from fixtures import make_fixture
    return make_fixture(tmp_path_factory.mktemp("fx"), n_sites=40, seed=0)


def build_model(cfg, seed=1, overrides=None, comm=None):
    import copy
    from mpi4py import MPI
    from model import derived, inputs, params
    from model.sim import Model
    p, _ = params.resolve(PARAMS, SCEN)
    p = copy.deepcopy(p)
    for k, v in (overrides or {}).items():
        params._set_dotted(p, k, v)
    d = derived.compute(p)
    c = inputs.load_config(cfg)
    paths = inputs.model_paths(c)
    sites, _ = inputs.load_sites(paths)
    faces, _ = inputs.load_faces(p, paths, list(sites["UID"]))
    nb, _ = inputs.load_neighbours(p, paths, sites)
    return Model(comm or MPI.COMM_WORLD, p, d, sites, faces, nb, seed)
