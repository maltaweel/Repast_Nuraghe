"""Helpers for the wave-2 tests (D044): tower-base models on the synthetic fixture (tests/fixtures.py).

The fixture face table has no route moves, so synthetic routes are made per land face: m moves whose c03 / c01 /
length add up exactly to the face's C03 / C01 / L_m; faces of the same face_id share their first cells (so tracks
of different communities overlap).
"""
from __future__ import annotations

import copy
import math

import numpy as np
import pandas as pd

from conftest import PARAMS, SCEN

TOWER_BASE = {"stages.tech_rules": None, "work_party.builders_rule": "tower_formula",
              "work_party.population_ceiling": None, "time.phase_frac": None, "time.start_rate_used": True,
              "time.start_rate": 0.25, "time.max_seasons": 3000, "sea.sea_kn": None,
              "cooperation.help_mode": "handover"}


def tb_params(overrides=None):
    from model import params
    p, _ = params.resolve(PARAMS, SCEN)
    ov = dict(TOWER_BASE)
    ov.update(overrides or {})
    return params.apply_overrides(copy.deepcopy(p), ov)


def synthetic_tb_faces(p, cfg_path, with_sea=False):
    """Tower-base face dicts {UID: [...]} + route-move arrays from the fixture face table."""
    from model import inputs
    from model import towerbase as mtb
    c = inputs.load_config(cfg_path)
    paths = inputs.model_paths(c)
    df = pd.read_parquet(paths["site_faces"])
    land = df[df["mode"] == "land"].sort_values(["UID", "face_rank"])
    cells, c03s, c01s, lens = [], [], [], []
    out = {}
    ptr = 0
    for row in land.to_dict("records"):
        C03, C01, L = int(row["C03"]), int(round(row["C01"])), float(row["L_m"])
        r = None
        legs = {f: (0.0, 0.0, 0.0, 0.0, 0) for f in p["cooperation"]["relay_fractions"]}
        if C03 > 0:
            m = max(2, C03 // 40)
            a = np.full(m, C03 // m, dtype=np.int64)
            a[: C03 - a.sum()] += 1
            b = np.full(m, C01 // m, dtype=np.int64)
            b[: C01 - b.sum()] += 1
            ln = np.full(m, L / m)
            base = 1_000_000 * (int(row["face_id"]) + 1)
            cid = base + np.arange(m)  # same face id -> same first cells
            r = (ptr, m)
            cells.append(cid)
            c03s.append(a)
            c01s.append(b)
            lens.append(ln)
            ptr += m
            legs = mtb._legs(p, a, ln, C03, L)
        out.setdefault(row["UID"], []).append({
            "mode": "land", "rank": int(row["face_rank"]), "face_id": int(row["face_id"]),
            "cls": str(row["source_class"]), "on_outcrop": bool(row["on_outcrop"]), "L": L,
            "mu": float(p["transport"]["baseline_mu"]), "rails": False, "C03": float(C03), "C": float(C03),
            "legs": {f: v[:4] for f, v in legs.items()}, "leg_moves": {f: v[4] for f, v in legs.items()},
            "route": r, "qx": 0.0, "qy": 0.0})
    moves = {"cell": np.concatenate(cells), "c03": np.concatenate(c03s).astype(float),
             "c01": np.concatenate(c01s).astype(float), "len": np.concatenate(lens)}
    return out, moves


def build_tb_model(cfg_path, seed=1, overrides=None, comm=None, net=None):
    from mpi4py import MPI
    from model import derived, inputs
    from model import towerbase as mtb
    from model.sim import Model
    p = tb_params(overrides)
    d = derived.compute(p)
    c = inputs.load_config(cfg_path)
    paths = inputs.model_paths(c)
    sites, _ = inputs.load_sites(paths)
    faces, moves = synthetic_tb_faces(p, cfg_path)
    xs = dict(zip(sites["UID"], zip(sites["x"], sites["y"])))
    for u, lst in faces.items():  # quarry point: 500 m east of the site per face rank
        for f in lst:
            f["qx"], f["qy"] = xs[u][0] + 500.0 * (f["rank"] + 1), xs[u][1]
    nb, _ = inputs.load_neighbours(p, paths, sites)
    extras = {"people_sea": {}}
    if p["cooperation"]["tracks"]:
        extras["tracks"] = mtb.Tracks(p, moves)
    if net is not None:
        extras["net"] = net
    return Model(comm or MPI.COMM_WORLD, p, d, sites, faces, nb, seed, extras), p, d, sites


def run_model(m):
    m.run()
    return m.gather_results()


def asks(a, snap, si=0):
    """OP085 O3: the asks of request si (the first max_asks valid candidates of that task) as (j, stage, kind)."""
    out = []
    while True:
        r = a.next_ask(si, snap)
        if r is None:
            return out
        out.append((r[0], a.req_states[si].stage, r[2]))
