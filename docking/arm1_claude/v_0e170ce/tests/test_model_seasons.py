"""Seasons: capacity = season_days x builders x hours_per_day; one season = one year; fluid work."""
import math

import pytest

from model.community import Chunk, Task, run_tasks


def test_capacity_days(pd_):
    p, _ = pd_
    hpd, B = p["time"]["hours_per_day"], 7
    tasks = [Task("build", [Chunk("build", 1000.0, disc=True)], 0.8)]
    used = run_tasks(tasks, B, hpd, p["time"]["season_days"])
    assert used == pytest.approx(1000.0 * 0.8 / (hpd * B))
    tasks = [Task("transport", [Chunk("transport", 1e9)], 1.0)]
    hours = []
    run_tasks(tasks, B, hpd, p["time"]["season_days"], on_hours=lambda l, o, h: hours.append(o))
    assert sum(hours) == pytest.approx(p["time"]["season_days"] * B * hpd)


def test_seasons_without_cooperation(fixture_cfg):
    """With no help, a site needs ceil(own MH / seasonal capacity) seasons (= years)."""
    from conftest import build_model
    m = build_model(fixture_cfg, overrides={"cooperation.requests": False})
    m.run()
    p = m.p
    cap = p["time"]["season_days"] * p["time"]["hours_per_day"]
    for a in m.agents.values():
        tot = sum(a.mh.values())
        assert a.mh_helpers == 0 and tot == pytest.approx(a.mh_own)
        yrs = a.finish_season - a.start_season + 1
        assert yrs == math.ceil(tot / (cap * a.builders) - 1e-9)
