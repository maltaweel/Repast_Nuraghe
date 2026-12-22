"""Helpers for the OP085 audit regression tests (tests/test_audit_*.py, DECISION_LOG D055).

Most tests use the synthetic fixture (tests/fixtures.py, 40 sites); a few use the real tables on a small subset.
"""
from __future__ import annotations

import copy
import math

import numpy as np

from conftest import PARAMS, ROOT, SCEN


def params(overrides=None):
    from model import params as mp
    p, _ = mp.resolve(PARAMS, SCEN)
    p = copy.deepcopy(p)
    for k, v in (overrides or {}).items():
        mp._set_dotted(p, k, v)
    return p


def model(cfg, seed=1, overrides=None):
    from conftest import build_model
    return build_model(cfg, seed=seed, overrides=overrides)


def started(m, pick, snap=None):
    """Activate and start the first agent satisfying pick; returns (agent, snap)."""
    for i, a in sorted(m.agents.items()):
        if pick(a):
            a.activate(0)
            m._active.add(i)
            snap = m.snapshot() if snap is None else snap
            m.world.snap = snap
            a.start_tower(snap)
            return a, snap
    raise AssertionError("no agent matches")


def land_face(rank, face_id, cls, L, C03, C038, C01, on=False, p=None):
    """A land face dict as model.inputs builds it (own rails flag by L, legs proportional)."""
    from model import mechanisms as mech
    p = p or params()
    mu = mech.land_mu(p, L)
    rails = mu == p["transport"]["mu_long"]
    C = C01 if rails else C038
    legs = {fr: (fr * C, fr * L, (1 - fr) * C, (1 - fr) * L) for fr in p["cooperation"]["relay_fractions"]}
    return {"mode": "land", "rank": rank, "face_id": face_id, "cls": cls, "on_outcrop": on, "L": L, "mu": mu,
            "rails": rails, "C03": C03, "C": C, "C038": C038, "C01": C01, "legs": legs, "region": face_id}


def chunk_sum(tasks, label):
    return sum(c.amt for t in tasks for c in t.chunks if c.label == label)


def isclose(a, b, rel=1e-12):
    return math.isclose(a, b, rel_tol=rel, abs_tol=1e-9)


def arr(x):
    return np.asarray(x, dtype=float)


__all__ = ["params", "model", "started", "land_face", "chunk_sum", "isclose", "arr", "ROOT", "PARAMS", "SCEN"]
