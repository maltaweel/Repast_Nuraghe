"""Wave 2 (D044): tracks and shared quarries, SCENARIOS.md 4.3 (A4, A5, factorial)."""
import math

import numpy as np

from wave2_helpers import build_tb_model, tb_params

from model import mechanisms as mech
from model import towerbase as mtb


def _moves():
    return {"cell": np.array([10, 11, 12, 13, 20, 11, 12]), "c03": np.array([30., 45, 30, 60, 30, 45, 30]),
            "c01": np.array([90., 120, 90, 200, 90, 120, 90]), "len": np.array([30., 42.43, 30, 30, 30, 42.43, 30])}


def test_claim_and_route_costs():
    p = tb_params({"cooperation.tracks": True})
    t = mtb.Tracks(p, _moves())
    assert t.costs(0, 4, {1}) is None  # nothing tracked yet
    assert math.isclose(t.claim(0, 4, 1), 30 + 42.43 + 30 + 30)
    assert t.claim(4, 7, 2) == 30.0  # cells 11, 12 already tracked by 1: only cell 20 is new
    m = np.array([True, True, True, True])
    ca, cb = t.costs(0, 4, {1})
    exp_a = sum(max(0.5 * L, c1 * 0.1 / 0.3) for L, c1 in zip([30, 42.43, 30, 30], [90, 120, 90, 200]))
    assert math.isclose(ca, exp_a) and math.isclose(cb, 90 + 120 + 90 + 200) and m.all()
    # route 2 (moves 4..6) for community 2 (not allied with 1): only its own cell 20 is usable
    ca, cb = t.costs(4, 7, {2})
    assert math.isclose(ca, max(0.5 * 30, 90 * 0.1 / 0.3) + 45 + 30)
    assert math.isclose(cb, 90 + max(0.5 * 42.43, 45 * 3) + max(0.5 * 30, 30 * 3))
    # allied with 1: cells 11 and 12 usable too
    ca2, cb2 = t.costs(4, 7, {2, 1})
    assert ca2 < ca or cb2 < cb


def test_transport_takes_cheaper_crew_on_tracks(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1, overrides={"cooperation.tracks": True})
    a = next(a for a in m.agents.values() if a.faces[0]["C03"] > 1000)
    f = a.faces[0]
    masses = a.tower_masses(0, f)
    base = mtb.transport_mh(p, d, f, masses, a.builders, 0, m.world.tracks, {a.idx})[1]
    a0, n = f["route"]
    m.world.tracks.claim(a0, a0 + n, a.idx)
    tracked = mtb.transport_mh(p, d, f, masses, a.builders, 0, m.world.tracks, {a.idx})[1]
    ca, cb = m.world.tracks.costs(a0, a0 + n, {a.idx})
    trip = lambda C: mech.trip_h_land(p, C, f["L"])  # noqa: E731
    exp = min(np.ceil(masses / 100).sum() * trip(ca), np.ceil(masses / 300).sum() * trip(cb))
    assert math.isclose(tracked, exp) and tracked <= base + 1e-9
    # a community not allied with the owner gets no benefit
    other = mtb.transport_mh(p, d, f, masses, a.builders, 0, m.world.tracks, {a.idx + 1000})[1]
    assert math.isclose(other, base)


def test_track_choice_cost_split_with_allies(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1, overrides={"cooperation.tracks": True,
                                                                 "cooperation.imitation": False})
    a = next(a for a in m.agents.values() if a.faces[0]["C03"] > 1000 and len(a.neighbours) >= 2)
    j, k = a.neighbours[0][0], a.neighbours[1][0]
    for i in (a.idx, j, k):
        m.agents[i].activate(0)
        m._active.add(i)
    a.trust[j] = a.trust[k] = 0.8
    m.agents[j].trust[a.idx] = m.agents[k].trust[a.idx] = 0.8
    snap = m.snapshot()
    m.world.snap = snap
    m.agents[j].start_tower(snap)
    m.agents[k].defector = True
    snap[k] = snap[k][:9] + (True,)
    assert a.allies() == {j, k}
    f = a.faces[0]
    a0, n = f["route"]
    length = float(m.world.tracks.len[a0:a0 + n].sum())
    ntask = len(m.agents[j].tasks)
    before = {id(t) for t in m.agents[j].tasks}
    tasks, _t = a.build_tasks_tb(0, 0, 0, 1, False)
    share = 2.0 * length / 2  # owner + one non-defector ally (k is a defector)
    trk = [t for t in tasks if t.stage == "track"][0]
    assert math.isclose(trk.chunks[0].amt, share)
    assert [t.stage for t in tasks].index("track") == [t.stage for t in tasks].index("dress") + 1
    jt = [t for t in m.agents[j].tasks if id(t) not in before]
    assert len(m.agents[j].tasks) == ntask + 1 and len(jt) == 1 and jt[0].stage == "track"
    walk = m.agents[j].builders * math.hypot(m.world.x[j] - f["qx"], m.world.y[j] - f["qy"]) / 1.39 / 3600
    assert math.isclose(jt[0].chunks[0].amt, share + walk)
    assert (m.world.tracks.owner[m.world.tracks.cid[a0:a0 + n]] == a.idx).all()


def test_shared_quarry_no_setup_on_ally_opened_face(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=1, overrides={"cooperation.shared_quarry": True})
    a = next(a for a in m.agents.values() if a.neighbours)
    j = a.neighbours[0][0]
    a.activate(0)
    m._active.add(a.idx)
    from model import mechanisms as mech_
    key = mech_.face_key(a.faces[0])  # O6 / O15: a face is its outcrop region
    m.world.opened[key] = {j}
    snap = m.snapshot()
    m.world.snap = snap
    t, _ = a.build_tasks_tb(0, 0, 0, 0, True)
    assert any(c.label == "setup" for c in t[0].chunks)  # j is not an ally
    a.trust[j] = 0.9
    m.agents[j].trust[a.idx] = 0.9
    snap[j] = snap[j][:8] + ((a.idx,),) + snap[j][9:]
    t, _ = a.build_tasks_tb(0, 0, 0, 0, False)
    assert not any(c.label == "setup" for c in t[0].chunks)
    assert a.idx in m.world.opened[key]


def test_tracks_run_and_report(fixture_cfg):
    m, p, d, _ = build_tb_model(fixture_cfg, seed=2, overrides={"cooperation.tracks": True, "time.start_rate": 1.0,
                                                                 "cooperation.shared_quarry": True})
    m.run()
    rows, _e, _t = m.gather_results()
    assert "mh_track" in rows[0] and sum(r["mh_track"] for r in rows) > 0
    assert all(math.isclose(r["mh_total"], sum(r[f"mh_{x}"] for x in m.labels)) for r in rows)
