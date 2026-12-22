"""Engine B section 22 outputs and the 87 RUN_LIST rows (resolution, twins, literature defaults)."""
import json
import math

import pandas as pd
import pytest

from engineb_helpers import PARAMS
from test_engineb_determinism import run_b, subset_scen

BASE = ["seed", "UID", "TWR_N", "elapsed_h", "days", "builders", "n_blocks", "stone_kg", "n_coop", "n_splits",
        "n_helpers", "mh_total", "mh_transport", "mh_other", "mh_idle", "mh_help"]
LIT = ["mh_quarry", "mh_dress", "mh_build", "mh_lift", "ox_h"]


def read(out, s=1):
    return pd.read_csv(out / f"seed_00{s}/sites_b.csv"), json.loads((out / f"seed_00{s}/island_b.json").read_text())


def test_columns_and_identity(tmp_path):
    scen = subset_scen(tmp_path, {"daybased.p_coop": 0.25}, "cols")
    run_b(scen, tmp_path / "o", (1, 1))
    df, isl = read(tmp_path / "o")
    assert list(df.columns) == BASE + ["run_signature"]
    walk = df["mh_help"]  # no help: helper hours and walk are 0
    assert (walk == 0).all()
    assert ((df["mh_total"] - (df["mh_transport"] + df["mh_other"] + df["mh_idle"])).abs() < 1e-6).all()
    assert ((df["mh_total"] - df["builders"] * df["elapsed_h"]).abs() < 1e-6).all()
    assert (df["mh_idle"] >= -1e-6).all()
    assert isl["island_days"] == df["days"].max() and isl["finished"]
    assert math.isclose(isl["island_mh"], df["mh_total"].sum())


def test_literature_and_phased_columns(tmp_path):
    scen = subset_scen(tmp_path, {"daybased.lit.lift": "stair", "time.phase_frac": 0.1}, "lit")
    s = __import__("yaml").safe_load(scen.read_text())
    s["family"] = "daybased_literature"
    scen.write_text(__import__("yaml").safe_dump(s))
    run_b(scen, tmp_path / "o", (2, 2))
    df, isl = read(tmp_path / "o", 2)
    assert list(df.columns) == BASE + LIT + ["phase", "start_day", "run_signature"]
    assert ((df["mh_other"] - (df["mh_quarry"] + df["mh_dress"] + df["mh_build"] + df["mh_lift"] + df["n_splits"]))
            .abs() < 1e-6).all()
    assert isl["island_days"] == (df["start_day"] + df["days"] - 1).max()
    assert sorted(df["phase"].unique()) == list(range(10))


def test_all_87_rows_resolve():
    from model_b import params, rows
    rs = rows.daybased_rows()
    assert len(rs) == 87
    fam = pd.Series([r["family"] for r in rs]).value_counts().to_dict()
    assert fam == {"daybased_parameter_ends": 48, "daybased_literature": 24, "daybased_cooperation": 14,
                   "daybased_baseline": 1}
    import tempfile
    from pathlib import Path
    d = Path(tempfile.mkdtemp())
    for r in rs:
        f = d / f"{r['name']}.yaml"
        f.write_text(__import__("yaml").safe_dump(r))
        p, _ = params.resolve(PARAMS, f)
        assert p["daybased"]["p_coop"] in (0, 0.25, 0.5, 0.75, 1) or p["daybased"]["site_coop_prob"] == 0.5


@pytest.mark.parametrize("a,b,lit_only", [("R056", "R187", False), ("R056", "R057", True)])
def test_twins(tmp_path, a, b, lit_only):
    """R056 = R187 (CHECK.md 4.4); lit_webster (R057) = the baseline (19.7 'lit_webster is the defaults')."""
    from model_b import rows
    import yaml
    rs = {r["name"]: r for r in rows.daybased_rows()}
    out = {}
    for n in (a, b):
        s = dict(rs[n])
        s["sites"] = yaml.safe_load(subset_scen(tmp_path, {}, "tmp").read_text())["sites"]
        f = tmp_path / f"{n}.yaml"
        f.write_text(yaml.safe_dump(s))
        run_b(f, tmp_path / n, (3, 3))
        out[n] = read(tmp_path / n, 3)[0]
    x, y = out[a].drop(columns=["run_signature"]), out[b].drop(columns=["run_signature"])
    if lit_only:
        y = y.drop(columns=LIT)
    pd.testing.assert_frame_equal(x, y)
