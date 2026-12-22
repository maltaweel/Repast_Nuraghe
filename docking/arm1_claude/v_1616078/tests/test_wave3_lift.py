"""Wave 3 (D049): lift rules, SCENARIOS.md 14.2 mass-graded lift, 14.3 earth ramps (stair sites, stair above h),
14.4 lift override (stair | lever | ramp), ramp.earth_density_kg_m3."""
import math

import numpy as np

from test_wave3_helpers import chunks, w3_model, w3_params

from model import derived
from model import wave3 as mw3

PROTO = "Nuraghe a corridoio (protonuraghe)"


def test_earth_cost_and_ramp_volumes():
    p = w3_params({"switch.lift_ramp": {"kind": "straight", "h_m": 3.0, "slope": 0.2, "width_m": 3.0}})
    assert math.isclose(mw3.earth_cost_ph_m3(p), (4.2 + 1.6 + 1600 / 50 * 50 * 0.000444) * 2)  # 13.0208
    p = w3_params({"ramp.earth_density_kg_m3": 1500, "switch.lift_ramp": {}})
    assert math.isclose(mw3.earth_cost_ph_m3(p), (4.2 + 1.5 + 30 * 50 * 0.000444) * 2)
    assert math.isclose(mw3.ramp_volume({"kind": "straight", "h_m": 3.0, "slope": 0.2, "width_m": 3.0}), 67.5)
    L = 14.0 / 0.12
    assert math.isclose(mw3.ramp_volume({"kind": "spiral", "h_m": 14.0, "slope": 0.12, "width0_m": 3.0,
                                         "width1_m": 1.5}), 0.12 * L * L * (1.5 - 0.5))


def test_graded_lift_by_hand():
    p = w3_params({"switch.lift_graded": {"mode": "rate"}})
    d = derived.compute(p)
    w = d["course_mass_shares"]
    cw = np.cumsum(w)
    m = np.array([450.0, 900.0, 300.0, 1200.0, 600.0] * 40)
    for mode, order in (("rate", m), ("order", np.sort(m)[::-1])):
        frac = (np.cumsum(order) - order) / order.sum()
        course = np.minimum(15, np.searchsorted(cw, frac, side="right"))
        lev = np.sum(order / 450.0 * course * 0.37)
        sta = np.sum((order / 450.0)[course >= 1]) * 0.37 * (1.0 / 0.9)
        assert math.isclose(mw3.graded_lift(p, d, m, "lever", mode, 450.0), lev)
        assert math.isclose(mw3.graded_lift(p, d, m, "stair", mode, 450.0), sta)
    assert math.isclose(mw3.graded_lift(p, d, m, "lever", "rate", 2500.0),
                        mw3.graded_lift(p, d, m, "lever", "rate", 450.0) * 450 / 2500)


def _lift(cfg, ov, pick):
    m, p, d, _ = w3_model(cfg, ov)
    a = next(a for i, a in sorted(m.agents.items()) if pick(a) and a.faces[0]["mode"] == "land")
    face = a.faces[0]
    pieces, _c = mw3.tower_pieces(a, face, a.tower_masses(0, face))
    return chunks(mw3.build_tasks(a, 0, 0, 0, True)[0])[("build", "lift")], pieces, p, d


def test_ramps_on_stair_sites_only(fixture_cfg):
    spec = {"kind": "spiral", "h_m": 7.5, "slope": 0.12, "width0_m": 3.0, "width1_m": 1.5}
    lift, pieces, p, d = _lift(fixture_cfg, {"switch.lift_ramp": spec}, lambda a: a.site_type != PROTO)
    above = d["course_mass_shares"][[k for k in range(16) if k * 0.9 >= 7.5]].sum()
    assert math.isclose(lift, mw3.ramp_volume(spec) * mw3.earth_cost_ph_m3(p) + len(pieces) * above * 0.37 / 0.9)
    lift, pieces, p, d = _lift(fixture_cfg, {"switch.lift_ramp": spec}, lambda a: a.site_type == PROTO)
    assert math.isclose(lift, len(pieces) * d["lift_ph_per_piece_lever"])  # protonuraghi keep the lever


def test_lift_override(fixture_cfg):
    lift, pieces, p, d = _lift(fixture_cfg, {"stages.lift_override": "lever"}, lambda a: a.site_type != PROTO)
    assert math.isclose(lift, len(pieces) * d["lift_ph_per_piece_lever"])
    lift, pieces, p, d = _lift(fixture_cfg, {"stages.lift_override": "stair"}, lambda a: a.site_type == PROTO)
    assert math.isclose(lift, len(pieces) * (1 - d["course_mass_shares"][0]) * 0.37 / 0.9)
    lift, pieces, p, d = _lift(fixture_cfg, {"stages.lift_override": "ramp"}, lambda a: True)
    assert math.isclose(lift, 0.5 * (14 / 0.2) * 14 * 3.0 * mw3.earth_cost_ph_m3(p))
    # override stair + a ramp switch (single-site cells, section 18): the ramp applies to every site
    spec = {"kind": "straight", "h_m": 4.0, "slope": 0.2, "width_m": 3.0}
    lift, pieces, p, d = _lift(fixture_cfg, {"stages.lift_override": "stair", "switch.lift_ramp": spec},
                               lambda a: a.site_type == PROTO)
    above = d["course_mass_shares"][5:].sum()
    assert math.isclose(lift, mw3.ramp_volume(spec) * mw3.earth_cost_ph_m3(p) + len(pieces) * above * 0.37 / 0.9)
