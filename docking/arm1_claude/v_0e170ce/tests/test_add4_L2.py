"""ADD-4 L2 (flag add4.bedrock_everywhere, default off): 'assume no loose stones'. Flag off: PARAMETERS.md 19 exactly
(joints on the outcrop, scree off it). Flag on: every site, on or off its outcrop, quarries bedrock along joints at
quarry_ph_m3_joints_low x volume x hardness; the scree rate is unused unless the row sets it. On-outcrop status still
sets the 15 m haul and the stone (unchanged)."""
import math

from audit_helpers import model, params

from model import mechanisms as mech
from model import params as mp
from model import wave3 as mw3

ON = {"add4.bedrock_everywhere": True}
OFF = {"add4.bedrock_everywhere": False}  # D065: L2 is ON by default for per-site tech-rule rows; the old rule = flag off


def test_flag_off_is_joints_on_scree_off(pd_):
    from model import derived
    p = params(OFF)  # D065: explicit OFF (the default is ON since D065)
    d = derived.compute(p)
    assert p["add4"]["bedrock_everywhere"] is False
    st = p["stages"]
    for cls in ("basalt", "limestone/marble"):
        h = mech.hardness(p, cls)
        assert mech.quarry_base_ph(p, d, True, cls) == st["quarry_ph_m3_joints_low"] * d["stone_m3_per_tower"] * h
        assert mech.quarry_base_ph(p, d, False, cls) == st["quarry_ph_m3_scree"] * d["stone_m3_per_tower"] * h


def test_flag_on_bedrock_everywhere(pd_):
    _p, d = pd_
    p = params(ON)
    st = p["stages"]
    for cls in ("basalt", "limestone/marble"):
        want = st["quarry_ph_m3_joints_low"] * d["stone_m3_per_tower"] * mech.hardness(p, cls)
        assert mech.quarry_base_ph(p, d, False, cls) == want == mech.quarry_base_ph(p, d, True, cls)
        assert mw3.quarry_ph(p, d, {"on_outcrop": False, "cls": cls}) == want  # wave-3 path (16.3 rates) too


def test_flag_on_in_the_model(fixture_cfg):
    m0, m1 = model(fixture_cfg, overrides=OFF), model(fixture_cfg, overrides=ON)  # D065: explicit OFF baseline
    off = [i for i, a in m0.agents.items() if not a.faces[0]["on_outcrop"]]
    assert off
    for i in off:
        a0, a1 = m0.agents[i], m1.agents[i]
        q0 = sum(c.amt for t in a0.build_tasks(0, 0, 0, True)[0] for c in t.chunks if c.label == "quarry")
        q1 = sum(c.amt for t in a1.build_tasks(0, 0, 0, True)[0] for c in t.chunks if c.label == "quarry")
        st = m1.p["stages"]
        assert math.isclose(q1 / q0, st["quarry_ph_m3_joints_low"] / st["quarry_ph_m3_scree"])
        assert a1.faces[0]["C"] == a0.faces[0]["C"]  # haul unchanged


def test_row_that_sets_the_scree_rate_keeps_it():
    p = mp.apply_overrides(params(ON), {"stages.quarry_ph_m3_scree": 3.0})
    assert p["add4"]["bedrock_everywhere"] is False
    p = mp.apply_overrides(params(), {"add4.bedrock_everywhere": True, "stages.quarry_ph_m3_scree": 3.0})
    assert p["add4"]["bedrock_everywhere"] is True  # the row sets the flag itself
