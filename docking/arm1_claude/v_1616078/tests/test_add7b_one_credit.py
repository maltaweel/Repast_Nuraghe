"""Spec addendum 7b: one +1 skill credit per completed stage task (tower or extra unit), to ONE community.
Owner alone -> owner; handover -> the helper, always (PI ruling: no base-work share test, also when the owner
finishes the remainder the helper left); join -> the helper if
its hands share f = h_eff / (B_owner + h_eff) > 0.5, else the owner (0.5 -> owner); several helpers: the one with
the largest f if f > 0.5. specialisation = false: a credit chosen for a helper is booked to nobody, and the owner's
own credits drive the skill curve. Lift and the mason vault earn no credit; b = 1 leaves the factor at 1. Credit is
booked when the task completes, nothing otherwise; helper credit travels as a credit-only report.
Addendum 2026-11-07j: a helper's share is its help part (one per task, never re-asked, done whole across seasons)."""
import pytest

from audit_helpers import model
from model import derived
from model import helptime as mht
from model import mechanisms as mech
from model.community import ACTIVE, Chunk, Task

STAGE = "quarry"


@pytest.fixture(scope="module")
def m_spec(fixture_cfg):
    return model(fixture_cfg)


@pytest.fixture(scope="module")
def m_nospec(fixture_cfg):
    return model(fixture_cfg, overrides={"cooperation.specialisation": False})


def _agents(m):
    a, h1, h2 = (m.agents[i] for i in sorted(m.agents)[:3])
    for x in (a, h1, h2):
        x.skill = {"quarry": 0.0, "dress": 0.0, "build": 0.0}
        x.credit_out = []
        x.held = []
        x.tasks = []
        x.n_multi_helper.clear()
        x.n_hov_remainder.clear()
    a.handover = False
    return a, h1, h2


def _part(m, a, task, h, hands, handover=False, builders=2):
    """Addendum 2026-11-07j: an accepted helper is a help part of the task, a task of h on its own pool."""
    a.builders = builders
    h.builders = hands
    seq = m.world.next_seq()
    if handover:
        a.handover = True
        return mht.make_handover_part(a, h, task, hands, 1.0, 0.0, mht.REQ, seq)
    return mht.make_join_part(a, h, task, hands, 1.0, 0.0, mht.REQ, seq)


def _season(m, a, task=None, builders=2, season=0):
    """One season of the owner (its task, then a tail that never ends) and of the helpers holding parts; reports
    applied."""
    a.status, a.builders = ACTIVE, builders
    if task is not None:
        a.tasks = [task, Task("build", [Chunk("lift", 1e12)], 1.0)]
    reps = mht.SeasonSim(m, season, {}, [a.idx]).run()
    for r in sorted(reps):
        m.agents[r[0]].apply_report(*r[1:])
    return reps


def _task(amt=500.0, stage=STAGE):
    return Task(stage, [Chunk(stage, amt, disc=True, join=True, cap=100)], 1.0)


def test_owner_alone_gets_one(m_spec):
    a, h1, _ = _agents(m_spec)
    _season(m_spec, a, _task())
    assert a.skill[STAGE] == 1.0 and h1.skill[STAGE] == 0.0


@pytest.mark.parametrize("hands,winner", [(3, "helper"), (2, "owner"), (1, "owner")])
def test_join_hands_share(m_spec, hands, winner):
    a, h1, _ = _agents(m_spec)
    tk = _task()
    _part(m_spec, a, tk, h1, hands)
    reps = _season(m_spec, a, tk)
    # f = 3/5 -> helper; 2/4 = 0.5 exactly -> owner; 1/3 -> owner. One credit in total, never fractional.
    assert (a.skill[STAGE], h1.skill[STAGE]) == ((0.0, 1.0) if winner == "helper" else (1.0, 0.0))
    assert all(r[5] in (0.0, 1.0) for r in reps)
    job = [r for r in reps if r[3] > 0]
    assert len(job) == 1 and job[0][5] == 0.0  # the job report itself carries no credit


def test_join_share_uses_hands_actually_applied(m_spec):
    """5 hands offered but the block cap leaves 2 (cap 4 - B 2): f = 2/4 -> owner."""
    a, h1, _ = _agents(m_spec)
    tk = Task(STAGE, [Chunk(STAGE, 500.0, disc=True, join=True, cap=4)], 1.0)
    pt = _part(m_spec, a, tk, h1, 5)
    assert pt.chunks[-1].hands == 2.0
    _season(m_spec, a, tk)
    assert (a.skill[STAGE], h1.skill[STAGE]) == (1.0, 0.0)


def test_helper_credit_once_over_seasons_and_only_at_completion(m_spec):
    a, h1, _ = _agents(m_spec)
    hpd = m_spec.p["time"]["hours_per_day"]
    tk = _task(amt=5 * hpd * 200.0)  # 3 helper hands + 2 owner hands: 200 days for each share
    pt = _part(m_spec, a, tk, h1, 3)
    for s in range(2):  # not complete after two seasons -> no credit yet; the part stays with h1
        _season(m_spec, a, tk if s == 0 else None, season=s)
        assert not pt.done and pt in h1.held and a.skill[STAGE] == 0.0 and h1.skill[STAGE] == 0.0
    _season(m_spec, a, season=2)
    assert pt.done and not tk.chunks
    assert (a.skill[STAGE], h1.skill[STAGE]) == (0.0, 1.0)
    _season(m_spec, a, _task(), season=3)  # later seasons do not repeat the credit
    assert h1.skill[STAGE] == 1.0 and a.skill[STAGE] == 1.0


def test_task_never_completed_gives_nothing(m_spec):
    a, h1, _ = _agents(m_spec)
    tk = _task(amt=1e9)
    _part(m_spec, a, tk, h1, 3)
    _season(m_spec, a, tk)
    assert tk.chunks and a.skill[STAGE] == 0.0 and h1.skill[STAGE] == 0.0


def test_one_helper_per_task(fixture_cfg):
    """Addendum j (replaces the two multi-helper tests): an accepted part is not asked again, so a task never has
    two request helpers (the ADD-7b largest-f rule among several helpers cannot arise)."""
    m = model(fixture_cfg, seed=2, overrides={"cooperation.accept_fixed": 1.0})
    m.run()
    assert m.finished and sum(a.n_help_recv for a in m.agents.values()) > 0
    assert all(not a.n_multi_helper for a in m.agents.values())


def test_handover_goes_to_helper(m_spec):
    a, h1, _ = _agents(m_spec)
    tk = _task(amt=500.0)
    _part(m_spec, a, tk, h1, 2, handover=True)
    _season(m_spec, a, tk)
    assert not tk.chunks and (a.skill[STAGE], h1.skill[STAGE]) == (0.0, 1.0)
    a.handover = False


def test_handover_part_spanning_seasons_goes_to_helper(m_spec):
    """Addendum j (replaces the three remainder / two-helper handover tests): the handed-over stage stays with the
    helper until done, across the season boundary; nothing goes back to the owner; the helper gets the credit."""
    a, h1, _ = _agents(m_spec)
    hpd = m_spec.p["time"]["hours_per_day"]
    tk = _task(amt=hpd * 2 * 150.0)  # 150 days at the helper's 2 hands
    pt = _part(m_spec, a, tk, h1, 2, handover=True)
    mh0, own0 = a.mh[STAGE], a.mh_own
    _season(m_spec, a, tk)
    assert not pt.done and pt in h1.held and (a.skill[STAGE], h1.skill[STAGE]) == (0.0, 0.0)
    assert a.mh[STAGE] - mh0 == pytest.approx(hpd * 2 * 90.0) and a.mh_own == own0  # all of it the helper's
    _season(m_spec, a, season=1)
    assert pt.done and (a.skill[STAGE], h1.skill[STAGE]) == (0.0, 1.0)
    assert not a.n_hov_remainder[STAGE] and not a.n_multi_helper[STAGE]
    a.handover = False


def test_handover_no_specialisation_gives_nobody(m_nospec):
    a, h1, _ = _agents(m_nospec)
    hpd = m_nospec.p["time"]["hours_per_day"]
    tk = _task(amt=hpd * 2 * 50.0)
    _part(m_nospec, a, tk, h1, 2, handover=True)
    reps = _season(m_nospec, a, tk)
    assert not tk.chunks and (a.skill[STAGE], h1.skill[STAGE]) == (0.0, 0.0)
    assert not [r for r in reps if r[5] > 0]
    a.handover = False


def test_no_specialisation_helper_chosen_gives_nobody(m_nospec):
    a, h1, _ = _agents(m_nospec)
    tk = _task()
    _part(m_nospec, a, tk, h1, 3)
    reps = _season(m_nospec, a, tk)
    assert (a.skill[STAGE], h1.skill[STAGE]) == (0.0, 0.0)
    assert not [r for r in reps if r[5] > 0]
    tk = _task()
    _part(m_nospec, a, tk, h1, 1)
    _season(m_nospec, a, tk, season=1)  # owner chosen: booked
    assert a.skill[STAGE] == 1.0


def test_no_specialisation_owner_credits_drive_the_curve(m_nospec):
    p, d = m_nospec.p, m_nospec.d
    assert not p["cooperation"]["specialisation"] and not mech.tower_base(p)
    assert mech.skill_factor(p, d, 0.0) == 1.0
    assert mech.skill_factor(p, d, 3.0) == pytest.approx(4.0 ** d["skill_exponent"]) and d["skill_exponent"] < 0
    a = m_nospec.agents[sorted(m_nospec.agents)[0]]
    a.skill = {"quarry": 3.0, "dress": 0.0, "build": 0.0}
    assert a.factor_owner("quarry") <= mech.skill_factor(p, d, 3.0) < 1.0


def test_lift_and_vault_give_no_credit(m_spec):
    a, h1, _ = _agents(m_spec)
    # build task: the helper joins only the lift (not discounted): its hands do not count, owner gets the credit
    tk = Task("build", [Chunk("build", 500.0, disc=True, join=False), Chunk("lift", 5000.0, join=True, cap=100)], 1.0)
    _part(m_spec, a, tk, h1, 10)
    _season(m_spec, a, tk)
    assert not tk.chunks and (a.skill["build"], h1.skill["build"]) == (1.0, 0.0)
    # lift alone (no discounted base): nobody
    a.skill["build"] = 0.0
    _season(m_spec, a, Task("build", [Chunk("lift", 500.0, join=True, cap=100)], 1.0), season=1)
    assert a.skill["build"] == 0.0
    # mason vault: no credit for anyone
    tk = Task("build", [Chunk("build", 500.0, disc=True, join=True, cap=100)], 1.0)
    tk.skill_credit = tk.helper_credit = False
    _part(m_spec, a, tk, h1, 5)
    _season(m_spec, a, tk, season=2)
    assert (a.skill["build"], h1.skill["build"]) == (0.0, 0.0)


@pytest.mark.parametrize("spec", [True, False])
def test_b1_factor_is_one_whatever_the_credits(m_spec, spec):
    p = {**m_spec.p, "cooperation": {**m_spec.p["cooperation"], "b": 1.0, "specialisation": spec}}
    d = derived.compute(p)
    assert d["skill_exponent"] == 0.0
    assert all(mech.skill_factor(p, d, n) == 1.0 for n in (0.0, 1.0, 7.0, 40.0))
