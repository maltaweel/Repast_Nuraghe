"""OP085 O3 (PARAMETERS.md 147, 160 'candidates asked per task before doing it oneself') and O21 part 2
(SCENARIOS.md 4.1: every asked candidate draws): every joinable task an owner reaches in the season is asked
(up to max_asks candidates, the first that accepts helps); a helper may take several jobs. Addendum 2026-11-07j:
no days are reserved, so only a community not started cannot help (no draw)."""
import numpy as np
from audit_helpers import model, started

from model.community import Chunk, HelperSlot, Task, help_days, run_tasks


def test_help_days_equals_the_dry_run_on_a_copy():
    rng = np.random.default_rng(5)
    for _ in range(500):
        ch = []
        for _k in range(int(rng.integers(1, 6))):
            if rng.random() < 0.2:
                ch.append(Chunk("transport", rng.uniform(0, 5000), join=True, relay=True, amt2=rng.uniform(0, 5000)))
            else:
                ch.append(Chunk("x", rng.uniform(0, 20000), disc=bool(rng.random() < .5), join=bool(rng.random() < .7),
                                cap=float(rng.choice([np.inf, rng.uniform(5, 200)]))))
        tk = Task("quarry", ch, float(rng.uniform(.5, 1)))
        B, hands, fh, hor = int(rng.integers(1, 150)), int(rng.integers(1, 150)), float(rng.uniform(.5, 1)), \
            float(rng.uniform(0, 90))
        c = [tk.clone()]
        sl = HelperSlot(-1, hands, fh, 90.0, c[0])
        run_tasks(c, B, 8, hor, sl)
        assert help_days(tk, B, 8, hands, fh, hor, 90.0) == sl.used


def test_every_reached_joinable_task_is_asked(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.imitation": False})
    for a in m.agents.values():
        a.activate(0)
        m._active.add(a.idx)
    snap = m.snapshot()
    m.world.snap = snap
    a = next(x for x in m.agents.values() if x.neighbours and x.towers >= 2 and x.builders >= 20)
    a.start_tower(snap)
    a.req = (1, 1, 1)
    a.plan_requests(snap)
    reached = [a.tasks[k].stage for k, _t in a.season_plan()]
    asked = [st.stage for st in a.req_states]
    assert len(asked) >= 2 and asked[0] == "quarry"  # not only the head task
    assert all(s in reached for s in asked)
    tr = next(t for t in a.tasks if t.stage == "transport")
    assert ("transport" in asked) == any(c.relay for c in tr.chunks)  # transport only for relay leg 1


def test_helper_takes_several_jobs_and_only_a_full_season_refuses_without_a_draw(fixture_cfg):
    """Addendum 2026-11-07j: accepting reserves no days, so a started helper is never out of days: after several
    accepted parts every further asked candidate still draws (O21 part 2); only a community not started is busy."""
    from model import helptime as mht
    m = model(fixture_cfg)
    h, _snap = started(m, lambda x: True)
    s = h.snapshot()
    acc, busy = h.consider(1, 1.0, s, 0, 0.5)
    assert not busy
    for k in (1, 2):
        o = m.agents[sorted(i for i in m.agents if i != h.idx)[k]]
        mht.make_join_part(o, h, Task("quarry", [Chunk("quarry", 1e6, disc=True, join=True)], 1.0), 5, 1.0, 0.0,
                           mht.REQ, k)
    assert len(h.held) == 2 and h.own_days() == m.p["time"]["season_days"]
    st = h.rng.bit_generator.state
    acc, busy = h.consider(3, 1.0, s, 0, 0.5)  # two parts held, no days reserved: it draws
    assert not busy and h.rng.bit_generator.state != st
    w = m.agents[sorted(i for i in m.agents if i != h.idx)[-1]]
    assert w.status == 0 and w.consider(1, 1.0, w.snapshot(), 0, 0.5) == (False, True)  # not started: busy


def test_a_season_helps_several_tasks_of_one_owner(fixture_cfg, monkeypatch):
    """O3: several tasks of one owner get help in one season (addendum j: one help part per task, made at the
    season's asks)."""
    from model.community import Community
    m = model(fixture_cfg, seed=2, overrides={"cooperation.accept_fixed": 1.0, "cooperation.imitation": False})
    m._runner = None
    made = []
    orig = Community.accept_reply

    def rec(self, si, j, acc, busy, kind):
        pt = orig(self, si, j, acc, busy, kind)
        if pt is not None:
            made.append((m.season, self.idx, id(pt.task)))
        return pt

    monkeypatch.setattr(Community, "accept_reply", rec)
    for _s in range(12):
        m.step()
    per = {}
    for s, i, t in made:
        per.setdefault((s, i), set()).add(t)
    assert max(len(v) for v in per.values()) >= 2
