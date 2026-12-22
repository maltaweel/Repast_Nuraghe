"""Helpers for the wave-3 tests (D049): headline-engine models with switches on the synthetic fixture
(tests/fixtures.py). Input tables of data/inputs/extra/ are keyed by the real UIDs, so the per-run inputs (food caps,
contrast distances, regions, wet shares) are set on W3Static(read=False) by the tests."""
from __future__ import annotations

import copy

import numpy as np

from conftest import PARAMS

FOOD_CENTRAL = {"catchment_file": "food/site_food_r1500.csv",
                "arable_share": {"I": 1.0, "II": 1.0, "III": 1.0, "IV": 1.0, "V": 0.0, "VI": 0.0, "VII": 0.0,
                                 "VIII": 0.0, "urban": 0.274, "water": 0.0},
                "cropped_share": 0.5, "net_yield_kg_ha": 440, "pasture_kg_ha": 15, "surplus_share": 0.2,
                "ration_kg": 1.0}


def w3_params(overrides=None):
    from model import params
    return params.apply_overrides(copy.deepcopy(params.load_yaml(PARAMS)), dict(overrides or {}))


def w3_model(cfg, overrides=None, seed=1, prep=None):
    """(model, p, d, sites). prep(static, sites, faces) may fill W3Static fields before the model is built."""
    from mpi4py import MPI
    from model import derived, inputs
    from model import wave3 as mw3
    from model.sim import Model
    p = w3_params(overrides)
    d = derived.compute(p)
    c = inputs.load_config(cfg)
    paths = inputs.model_paths(c)
    sites, _ = inputs.load_sites(paths)
    faces, _ = inputs.load_faces(p, paths, list(sites["UID"]))
    xy = dict(zip(sites["UID"], zip(sites["x"], sites["y"])))
    for u, lst in faces.items():  # quarry point: 400 m east of the site per face rank (fixture has no src_x/src_y)
        for f in lst:
            f["qx"], f["qy"] = xy[u][0] + 400.0 * (f["rank"] + 1), xy[u][1]
    nb, _ = inputs.load_neighbours(p, paths, sites)
    st = mw3.W3Static(p, sites, read=False)
    if prep is not None:
        prep(st, sites, faces)
    return Model(MPI.COMM_WORLD, p, d, sites, faces, nb, seed, {"w3": st}), p, d, sites


def headline_model(cfg, seed=1, overrides=None):
    from conftest import build_model
    return build_model(cfg, seed=seed, overrides=overrides)


def run(m):
    m.run()
    return m.gather_results()


def activate(m, pick):
    """Activate the first agent satisfying pick (index order) and start its first tower; returns (agent, snap)."""
    for i, a in sorted(m.agents.items()):
        if pick(a):
            a.activate(0)
            m._active.add(i)
            snap = m.snapshot()
            m.world.snap = snap
            a.start_tower(snap)
            return a, snap
    raise AssertionError("no agent")


def chunks(tasks):
    """{(stage, label): amount} of a task list (amounts of equal keys add)."""
    out = {}
    for tk in tasks:
        for c in tk.chunks:
            out[(tk.stage, c.label)] = out.get((tk.stage, c.label), 0.0) + c.amt + c.amt2
    return out


def test_helpers_build_a_switched_model(fixture_cfg):
    m, p, d, sites = w3_model(fixture_cfg, {"switch.vault_dress": {"v": 0.1}})
    assert m.w3 and all(a.w3 is not None for a in m.agents.values())
    assert "w3const" in p and "ramp" not in p and p["switch"] == {"vault_dress": {"v": 0.1}}
    assert np.isclose(p["w3const"]["vault_dress_ph_m3"], 59.5)
