"""Wave 2 (D044): route moves of the tower-base faces (scripts/prep_routes.py, C40): built from the current face
table, every route adds up to the table's C03, C01 and L_m, and the model refuses a stale routes file."""
import json

import numpy as np
import pandas as pd
import pytest

from conftest import ROOT

from model import towerbase as mtb
from model.params import sha256_file
from wave2_helpers import tb_params

from model import inputs as _minputs  # noqa: E402

FACES = _minputs.model_paths(_minputs.load_config(ROOT / "config.yaml"))["site_faces"]  # OP085 ADD-2: add2/ tables


def test_routes_match_face_table():
    js, npz, idx = mtb.routes_paths(FACES)
    rec = json.loads(js.read_text())
    assert rec["faces_sha256"] == sha256_file(FACES) and rec["k_quarries"] == 5
    z = np.load(npz)
    ri = pd.read_parquet(idx)
    f = pd.read_parquet(FACES)
    land = f[(f["mode"] == "land") & (f["face_rank"] < 5)]
    assert len(ri) == int((land["C03"] > 0).sum())  # every face with a route has its moves
    tab = land.set_index(["UID", "face_id"])
    for r in ri.sample(400, random_state=1).itertuples():
        a, n = r.ptr0, r.n_moves
        t = tab.loc[(r.UID, r.face_id)]
        assert int(z["c03"][a:a + n].sum()) == int(t["C03"]) and int(z["c01"][a:a + n].sum()) == int(t["C01"])
        assert abs(float(z["len"][a:a + n].sum()) - float(t["L_m"])) < 1e-6


def test_stale_routes_refused(tmp_path):
    js, npz, idx = mtb.routes_paths(FACES)
    for f in (js, npz, idx):
        (tmp_path / f.name).write_bytes(f.read_bytes())
    other = tmp_path / "site_faces.parquet"
    pd.read_parquet(FACES).head(10).to_parquet(other)
    with pytest.raises(ValueError):
        mtb.check_routes(tb_params(), other)
    with pytest.raises(FileNotFoundError):
        mtb.check_routes(tb_params(), tmp_path / "sub" / "site_faces.parquet")
