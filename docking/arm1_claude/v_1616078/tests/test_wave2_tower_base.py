"""Wave 2 (D044): the tower-formula base, SCENARIOS.md 3.1 (stages), 3.2 (work party), 3.3 (blocks, crews,
routes, relay legs at mu 0.3), 3.4 (start)."""
import math

import numpy as np
import pandas as pd
import pytest

from conftest import ROOT
from wave2_helpers import build_tb_model, run_model, tb_params

from model import mechanisms as mech


def test_builders_tower_formula_first_site_draw(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=3)
    for i, a in m.agents.items():
        u = np.random.default_rng([3, a.uidn]).uniform(0.9, 1.1)
        B = int(min(200, max(50, round(round(50 + 25 * (a.towers - 1)) * u))))
        assert a.builders == B == int(m.builders[i])
        assert a.residents == float(B)


def test_blocks_mass_factor_one_drawn_after_U(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=2)
    for a in list(m.agents.values())[:8]:
        masses, tw = a._blocks()
        rng = np.random.default_rng([2, a.uidn])
        rng.uniform(0.9, 1.1)  # first draw: U of the builders formula
        exp, cum, tow = [], 0.0, []
        while cum < 1350e3 * a.towers:
            x = min(max(float(rng.lognormal(math.log(450), 0.6)), 60.0), 2400.0)
            tow.append(min(int(cum // 1350e3), a.towers - 1))
            exp.append(x)
            cum += x
        assert np.array_equal(masses, np.array(exp)) and np.array_equal(tw, np.array(tow))
        assert a.mf_site == 1.0 and mech.mass_factor(p, "basalt") == 1.0


def test_stage_labour_webster_and_skill_curve(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1)
    assert d["tb_quarry_ph"] == 2500.0 and d["tb_dress_ph"] == 10400.0 and d["tb_build_ph"] == 5600.0
    a = next(a for a in m.agents.values() if a.towers == 1)
    tasks, tonnes = a.build_tasks_tb(0, 0, 0, 0, True)
    stages = [t.stage for t in tasks]
    assert stages[:2] == ["quarry", "dress"] and stages[-1] == "build"  # chain quarry -> dress -> transport -> build
    q = {c.label: c.amt for c in tasks[0].chunks}
    assert q == {"setup": 200.0, "quarry": 2500.0}  # no joints/scree, no hardness, setup an undiscounted extra
    assert [c.amt for c in tasks[1].chunks] == [10400.0]
    assert math.isclose(sum(c.amt for c in tasks[-1].chunks), 5600.0)  # O4: laid course by course
    assert not tasks[0].chunks[0].disc and tasks[0].chunks[1].disc
    # skill curve (1 + n)^log2(b) applies whatever specialisation is; no within-site learning
    a.skill["dress"] = 1.0
    a.tower = 3
    assert math.isclose(a.factor_owner("dress"), 0.85) and mech.learning_factor(p, 3) == 1.0
    p2 = tb_params({"cooperation.b": 1})
    from model import derived
    assert mech.skill_factor(p2, derived.compute(p2), 5.0) == 1.0


def test_transport_crews_100kg_no_split_mu03(fixture_cfg):
    from model import towerbase as mtb
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1)
    a = next(a for a in m.agents.values() if a.faces[0]["C03"] > 300)
    f = a.faces[0]
    masses = a.tower_masses(0, f)
    l1, l2, h, pieces, cuts = mtb.transport_mh(p, d, f, masses, a.builders, 0)
    crew = np.ceil(masses / 100.0).sum()
    trip = max(f["C03"], 100) / 0.27 / 3600 + max(f["L"], 100) / 1.39 / 3600 + 0.25
    assert cuts == 0 and len(pieces) == len(masses) and math.isclose(l2, crew * trip, rel_tol=1e-12)
    l1, l2, h, _p, _c = mtb.transport_mh(p, d, f, masses, a.builders, 2)
    c1, L1, c2, L2 = f["legs"][0.5]
    assert math.isclose(l1, crew * (c1 / 0.27 / 3600 + L1 / 1.39 / 3600 + 0.125), rel_tol=1e-12)
    assert math.isclose(l2, crew * (c2 / 0.27 / 3600 + L2 / 1.39 / 3600 + 0.125), rel_tol=1e-12)
    assert c1 + c2 == f["C03"]


def test_real_faces_cheapest_k_and_mu03_legs():
    """3.3 on the real tables: land faces face_rank < k in C03 order; the mu-0.3 relay hand-off is the table's
    hand-off (same leg lengths), leg costs add up to C03."""
    from model import inputs, params, towerbase as mtb
    p = tb_params()
    paths = inputs.model_paths(inputs.load_config(ROOT / "config.yaml"))
    paths["no_sea"] = True
    df = pd.read_parquet(paths["site_faces"])
    uids = sorted(df["UID"].unique())[::97]
    faces, counts, _m, src, _h = mtb.load_faces(p, paths, uids)
    tab = df.set_index(["UID", "face_id"])
    for u in uids:
        c03 = [f["C03"] for f in faces[u]]
        assert c03 == sorted(c03) and counts[u] == len(faces[u]) <= 5
        for f in faces[u]:
            r = tab.loc[(u, f["face_id"])]
            assert f["C"] == f["C03"] == float(r["C03"]) and f["L"] == float(r["L_m"]) and not f["rails"]
            if f["route"] is not None:
                for fr in p["cooperation"]["relay_fractions"]:
                    c1, l1, c2, l2 = f["legs"][fr]
                    tg = f"f{int(round(fr * 100))}"
                    assert abs(l1 - float(r[f"leg1_L_{tg}"])) < 1e-6 and c1 + c2 == f["C03"]


def test_unphased_start_and_run_finishes(fixture_cfg):
    m, p, d, sites = build_tb_model(fixture_cfg, seed=4)
    order = np.random.default_rng([4, 99991]).permutation(len(sites))
    rows, edges, trust = run_model(m)
    starts = {r["idx"]: r["start_season"] for r in rows}
    # start_rate 0.25 of N per season, in the run-stream permutation order
    per = 0.25 * len(sites)  # fixture: 40 sites -> 10 per season
    for k, i in enumerate(order):
        assert starts[int(i)] == math.ceil((k + 1) / per - 1e-9) - 1
    assert all(r["finish_season"] >= r["start_season"] >= 0 for r in rows) and m.finished
    assert all(r["mh_lift"] == 0.0 and r["mh_split"] == 0.0 for r in rows)


def test_tower_base_requires_both_keys(fixture_cfg):
    with pytest.raises(NotImplementedError):
        build_tb_model(fixture_cfg, overrides={"work_party.builders_rule": None})
