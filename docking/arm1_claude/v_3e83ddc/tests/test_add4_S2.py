"""ADD-4 S2: the levied days per community and season may not exceed switch.levy.days; the check uses the days
actually booked in the season (live, shared by every slot of the community), the excess carries to the next season.
Was: a man-hour budget days x share x B_j x hours_per_day, under which a party joined with capped hands could be levied
for more than `days` days."""
import math
from collections import defaultdict

from test_wave3_helpers import run, w3_model

from model import wave3 as mw3

LEVY = {"share": 0.5, "min_towers": 2, "R_m": 15000, "days": 40}


def test_days_budget_and_carry(fixture_cfg):
    m, *_ = w3_model(fixture_cfg, {"switch.levy": LEVY}, seed=1)
    lv = m.world.levy
    seat = next(i for i in lv.lists if lv.lists[i])
    a, j = m.agents[seat], lv.lists[seat][0]

    class T:
        levy = None

    lv.new_season(0)
    s = lv.slot(a, T())
    assert s.j == j and lv.left(j) == LEVY["days"]
    lv.book(a, s, "quarry", 1.0, 30.0)
    s2 = lv.slot(a, T())  # a second task the same season sees the days booked by the first (live check)
    assert s2.j == j and math.isclose(lv.left(j), 10.0) and math.isclose(s2.left, 10.0)
    lv.book(a, s2, "dress", 1.0, 15.0)  # 45 > 40 days: 5 days excess
    assert lv.left(j) < 0 and (lambda s3: s3 is None or s3.j != j)(lv.slot(a, T()))
    lv.new_season(1)
    assert math.isclose(lv.allowed(j), LEVY["days"] - 5.0) and math.isclose(lv.left(j), 35.0)  # excess carried
    lv.new_season(2)
    assert lv.left(j) == LEVY["days"]  # nothing booked in season 1: no carry


def test_levied_days_never_exceed_days(fixture_cfg, monkeypatch):
    booked = defaultdict(float)
    orig = mw3.Levy.book

    def book(self, a, s, stage, h, days):
        booked[(self.season, s.j)] += days
        return orig(self, a, s, stage, h, days)

    monkeypatch.setattr(mw3.Levy, "book", book)
    m, *_ = w3_model(fixture_cfg, {"switch.levy": LEVY}, seed=1)
    rows = run(m)[0]
    assert m.finished and sum(r["mh_levy"] for r in rows) > 0
    assert booked and max(booked.values()) <= LEVY["days"] + 1e-9


def test_capped_hands_stop_after_days(fixture_cfg):
    """A levied party joined with capped hands (1 hand of share x B_j) works `days` days, not days x share x B_j.
    Addendum 2026-11-07j: the levied work is a part on j's own pool (helptime.SeasonSim, the path the model runs)."""
    from model import helptime as mht
    from model.community import ACTIVE, Chunk, Task
    m, p, *_ = w3_model(fixture_cfg, {"switch.levy": LEVY}, seed=1)
    lv = m.world.levy
    seat = next(i for i in lv.lists if lv.lists[i] and m.agents[lv.lists[i][0]].builders * LEVY["share"] > 1)
    a = m.agents[seat]
    a.activate(0)
    lv.new_season(0)
    hpd = p["time"]["hours_per_day"]
    task = Task("quarry", [Chunk("quarry", 1e9, join=True, cap=a.builders + 1)], 1.0)  # room for 1 levied hand
    a.status, a.tasks = ACTIVE, [task]
    mht.SeasonSim(m, 0, m.snapshot(), [a.idx]).run()
    j = lv.lists[seat][0]
    assert task.levy_part.idx == j and task.levy_part.chunks[0].hands == 1.0
    assert math.isclose(lv.used[j], LEVY["days"])  # 40 levied days, then the budget is spent
    assert math.isclose(a.w3.mh_levy, LEVY["days"] * hpd * 1.0)
