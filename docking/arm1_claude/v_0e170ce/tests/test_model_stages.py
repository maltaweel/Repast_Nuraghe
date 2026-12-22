"""Stage labour: quarry (joints/scree x hardness), dressing by towers (+ facade), walling, lifting,
learning vs skill (larger discount, never both)."""
import copy
import math

import pytest

from model import mechanisms as mech


def test_quarry(pd_):
    p, d = pd_
    # spec addendum 4 L2 (add4.bedrock_everywhere ON for every row, D065): bedrock along joints at every site, on or
    # off its outcrop (the scree rate unused)
    assert p["add4"]["bedrock_everywhere"]
    assert mech.quarry_base_ph(p, d, True, "basalt") == pytest.approx(2 * d["quarry_ph_per_tower_joints_low"])
    assert mech.quarry_base_ph(p, d, False, "basalt") == pytest.approx(2 * d["quarry_ph_per_tower_joints_low"])
    assert mech.quarry_base_ph(p, d, False, "andesite") == pytest.approx(d["quarry_ph_per_tower_joints_low"])
    # pre-L2 rule (add4.bedrock_everywhere false, as a row setting stages.quarry_rule): joints on the outcrop,
    # scree off it (PARAMETERS.md 19)
    p0 = copy.deepcopy(p)
    p0["add4"]["bedrock_everywhere"] = False
    assert mech.quarry_base_ph(p0, d, True, "basalt") == pytest.approx(2 * d["quarry_ph_per_tower_joints_low"])
    assert mech.quarry_base_ph(p0, d, False, "basalt") == pytest.approx(2 * d["quarry_ph_per_tower_scree"])
    assert mech.quarry_base_ph(p0, d, False, "andesite") == pytest.approx(d["quarry_ph_per_tower_scree"])


def test_dressing_by_towers(pd_):
    p, d = pd_
    assert mech.dress_base_ph(p, d, 1, "granite") == 0
    assert mech.dress_base_ph(p, d, 2, "limestone/marble") == pytest.approx(d["dress_ph_per_tower_webster"])
    assert mech.dress_base_ph(p, d, 2, "granite") == pytest.approx(2 * d["dress_ph_per_tower_webster"])
    for t in (3, 5, 7):
        assert mech.dress_base_ph(p, d, t, "granite") == pytest.approx(
            2 * (d["dress_ph_per_tower_webster"] + d["facade_extra_ph_per_tower"]))


def test_build_and_lift(pd_):
    p, d = pd_
    assert mech.build_base_ph(d) == d["build_ph_per_tower"]
    assert mech.lift_ph_per_piece(p, d, "Nuraghe a corridoio (protonuraghe)") == d["lift_ph_per_piece_lever"]
    assert mech.lift_ph_per_piece(p, d, "Nuraghe complesso") == d["lift_ph_per_piece_stair"]


def test_learning_vs_skill(pd_):
    p, d = pd_
    lr, b = p["stages"]["learning_rate"], p["cooperation"]["b"]
    assert mech.learning_factor(p, 2) == pytest.approx((1 - lr) ** 2)
    assert mech.skill_factor(p, d, 3) == pytest.approx(4 ** math.log2(b))
    # owner takes the larger discount, never the product
    for t, n in [(0, 0), (0, 5), (3, 1), (2, 2), (4, 10)]:
        f = mech.owner_factor(p, d, t, n)
        assert f == pytest.approx(min((1 - lr) ** t, (1 + n) ** math.log2(b)))
        if t and n:
            assert f > (1 - lr) ** t * (1 + n) ** math.log2(b)


def test_tasks_of_a_tower(pd_, fixture_cfg):
    from conftest import build_model
    m = build_model(fixture_cfg)
    for a in m.agents.values():
        a.activate(0)
        t = min(1, a.towers - 1)
        a.tower, a.skill = t, {"quarry": 0.0, "dress": 0.0, "build": 0.0}
        tasks, tonnes = a.build_tasks(t, 0, 0)
        st = {tk.stage: tk for tk in tasks}
        assert st["quarry"].factor == pytest.approx((1 - p_lr(a.p)) ** t)
        build = [c for c in st["build"].chunks if c.label == "build"]  # O4: one chunk per course
        assert sum(c.amt for c in build) == pytest.approx(a.d["build_ph_per_tower"]) and all(c.disc for c in build)
        lift = [c for c in st["build"].chunks if c.label == "lift"]
        assert lift and not any(c.disc for c in lift)
        assert ("dress" in st) == (a.towers > p_none(a.p))


def p_lr(p):
    return p["stages"]["learning_rate"]


def p_none(p):
    return p["stages"]["dress_none_max_towers"]
