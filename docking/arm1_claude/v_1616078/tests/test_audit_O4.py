"""OP085 O4 (PARAMETERS.md 156: join_hands_per_block build 6 persons per BLOCK, 'build: per course, 16 courses'):
walling and lifting are laid course by course; the hands cap of course k is 6 x the blocks of that course."""
from audit_helpers import model

import numpy as np


def test_build_cap_per_block_of_the_course(fixture_cfg):
    m = model(fixture_cfg)
    a = next(iter(m.agents.values()))
    a.activate(0)
    tasks, _t = a.build_tasks(0, 0, 0)
    build = next(t for t in tasks if t.stage == "build")
    walls = [c for c in build.chunks if c.label == "build"]
    w = a.d["course_mass_shares"]
    assert len(walls) == len(w)
    pieces = sum(c.amt for c in next(t for t in tasks if t.stage == "build").chunks if c.label == "build")
    assert np.isclose(pieces, a.d["build_ph_per_tower"])
    caps = np.array([c.cap for c in walls])
    jh = a.p["cooperation"]["join_hands_per_block"]["build"]
    npieces = caps[0] / (jh * w[0])
    assert np.allclose(caps, jh * npieces * w)  # 6 x pieces of the course
    assert caps.sum() > jh * a.d["n_courses"]  # not a flat 6 x 16 = 96 hands for the whole tower
