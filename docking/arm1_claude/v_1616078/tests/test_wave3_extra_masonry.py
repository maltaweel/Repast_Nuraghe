"""Wave 3 (D049): extra masonry, SCENARIOS.md section 12: wall / village / rifascio volumes, units built after the
towers on their own block streams default_rng([seed, uid_int, 1301, k]), rifascio draw [seed, uid_int, 1306]."""
import math

import numpy as np

from test_wave3_helpers import chunks, run, w3_model, w3_params

from model import mechanisms as mech
from model import wave3 as mw3

WALL = {"min_towers": 5, "perimeter_by_towers": [145.0], "height_m": 6.8, "thickness_m": 1.9, "fill": 0.8}
VILLAGE = {"min_towers": 2, "huts_by_towers": [0, 20, 30, 40, 60, 60, 60], "hut_diam_m": 4.5, "wall_thick_m": 1.0,
           "wall_height_m": 1.0, "fill": 0.8}
RIF = {"min_towers": 4, "perimeter_m": 80, "height_m": 7.0, "thickness_m": 3.0, "fill": 0.8, "share": 0.2}


def test_unit_volumes():
    p = w3_params({"switch.extra_units": {"wall": WALL, "village": VILLAGE}})
    u = mw3.unit_volumes(p, 1, 123, 5)
    assert [x["kind"] for x in u] == ["wall", "village"] and [x["k"] for x in u] == [0, 1]
    assert math.isclose(u[0]["m3"], 145.0 * 6.8 * 1.9 * 0.8)
    assert math.isclose(u[1]["m3"], 60 * math.pi * 5.5 * 1.0 * 1.0 * 0.8)
    assert math.isclose(u[0]["tonnes"], u[0]["m3"] * 2.386)
    u = mw3.unit_volumes(p, 1, 123, 2)  # no wall below 5 towers; village k = 0
    assert [(x["kind"], x["k"]) for x in u] == [("village", 0)]
    assert mw3.unit_volumes(p, 1, 123, 1) == []
    pr = w3_params({"switch.rifascio": RIF})
    hits = [s for s in range(1, 200) if mw3.unit_volumes(pr, s, 42, 4)]
    assert hits == [s for s in range(1, 200) if np.random.default_rng([s, 42, 1306]).random() < 0.2]
    assert mw3.unit_volumes(pr, hits[0], 42, 3) == []
    assert math.isclose(mw3.unit_volumes(pr, hits[0], 42, 4)[0]["m3"], 80 * 7.0 * 3.0 * 0.8)


def test_units_are_built_after_the_towers(fixture_cfg):
    m, p, d, sites = w3_model(fixture_cfg, {"switch.extra_units": {"wall": WALL, "village": VILLAGE}}, seed=1)
    res = run(m)
    assert m.finished
    a = next(a for a in m.agents.values() if a.towers >= 5)
    assert a.n_build == a.towers + 2 and a.tower == a.n_build
    # tower log: units have tower index >= TWR_N
    assert sorted(t for t, *_ in a.face_log) == list(range(a.n_build))
    # unit blocks: own stream, headline block law, target = tonnes x 1000 x mf
    u = a.w3.units[0]
    face = a.faces[0]
    m2 = mw3.tower_masses(a, a.towers, face)
    ref, _ = mech.draw_blocks(np.random.default_rng([1, a.uidn, 1301, 0]), p, 1, a.mf_site, tonnes=u["tonnes"])
    assert np.allclose(m2, ref * mech.mass_factor(p, face["cls"]) / a.mf_site)
    # unit stages: quarry = site rate x m3 x hardness, dress 0, build = 700 x 8 x t/1350 x 0.5 + lever lift
    ch = chunks(mw3.build_tasks(a, a.towers, 0, 0, True)[0])
    hard = mech.hardness(p, face["cls"])
    rate = mech.quarry_base_ph(p, d, face["on_outcrop"], face["cls"]) / hard / d["stone_m3_per_tower"]
    assert math.isclose(ch[("quarry", "quarry")], rate * u["m3"] * hard)
    assert ch.get(("dress", "dress"), 0.0) == 0.0
    assert math.isclose(ch[("build", "build")], 2800.0 * u["tonnes"] / 1350.0)
    pieces, _c = mw3.tower_pieces(a, face, m2)
    assert math.isclose(ch[("build", "lift")], len(pieces) * 0.37 * (math.ceil(6.8 / 0.9) - 1) / 2.0)
    rows = {r["idx"]: r for r in res[0]}
    assert rows[a.idx]["n_units"] == 2
