"""Spec addendum ADD-1 (supervisor 2026-11-05 11:43): a site whose dry-ground route to face 0 is at most
near_site_fixed_face_m (1000 m) always quarries from face 0: no face draws (skipped), no Q choice, no imitation of the
face (the other dimensions are imitated); sites farther away keep the choice. Engine A headline and tower base."""
import numpy as np
from audit_helpers import model, params

from model import mechanisms as mech
from model.community import DONE


def test_parameter_resolved_and_rule():
    p = params()
    assert p["addendum"]["near_site_fixed_face_m"] == 1000
    near = [{"mode": "land", "L": 1000.0}]
    far = [{"mode": "land", "L": 1000.5}]
    assert mech.near_site(p, near) and not mech.near_site(p, far)


def test_near_site_never_draws_or_changes_the_face(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.epsilon": 1.0, "cooperation.p_imit": 1.0})
    a = next(x for x in m.agents.values() if x.near and len(x.faces) >= 2 and x.neighbours)
    a.activate(0)
    other = a.faces[1]
    j = a.neighbours[0][0]
    snap = {j: (DONE, 10, 0, 0, 0, 0.0, 0.1, ("land", mech.face_key(other), (0, 1, 0), 0, 0), (), False)}
    ref = np.random.default_rng()
    ref.bit_generator.state = a.rng.bit_generator.state
    a.start_tower(snap)
    for _ in range(1 + 2 * (len(a.dims) - 1)):  # u_imit + two draws per NON-face dimension
        ref.random()
    assert a.rng.bit_generator.state == ref.bit_generator.state
    assert a.strategy[0] == 0 and a.req == (0, 1, 0)  # face 0 kept, the other dimensions imitated
    q0 = a.qd["face"].copy()
    a.tower_own_h = 1.0
    a.finish_tower(0, snap, defer_start=True)
    assert np.array_equal(a.qd["face"], q0)  # no Q update of the face


def test_far_site_keeps_the_choice(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.epsilon": 1.0, "cooperation.imitation": False})
    far = [x for x in m.agents.values() if not x.near and len(x.faces) >= 2]
    assert far
    seen = set()
    for a in far:
        a.activate(0)
        for _ in range(6):
            a.start_tower({})
            seen.add(a.strategy[0])
    assert len(seen) >= 2


def test_fixed_quarry_face_overrides(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.fixed_quarry_face": 1})
    a = next(x for x in m.agents.values() if x.near and len(x.faces) >= 2)
    assert a.face_fixed() == 1
