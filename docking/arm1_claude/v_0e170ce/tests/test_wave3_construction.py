"""Wave 3 (D049): construction switches, SCENARIOS.md 14.1 vault dressing, 14.5 foundations, 14.6 mortar, 14.7 rubble
fill, 14.8 field clearance, 14.9 mudbrick tops, 14.11 bichrome facing, 14.12 ox carts, 14.13 size draw, and the
stage rates of 16.3. Each switch is compared with the headline tasks of the same site and face (for_estimate)."""
import math

import numpy as np

from test_wave3_helpers import chunks, headline_model, run, w3_model

from model import mechanisms as mech
from model import wave3 as mw3

VOL = 1350.0 * 1000.0 / 2386.0


def _pair(cfg, ov, pick, seed=1, prep=None, fi=0, t=0):
    m, p, d, _ = w3_model(cfg, ov, seed=seed, prep=prep)
    h = headline_model(cfg, seed=seed)
    i = next(i for i, a in sorted(m.agents.items()) if pick(a))
    a, b = m.agents[i], h.agents[i]
    return a, b, p, d, chunks(mw3.build_tasks(a, t, fi, 0, True)[0]), chunks(b.build_tasks(t, fi, 0, True)[0])


def test_vault_dress(fixture_cfg):
    for v in (0.1, 0.3):
        for pick in (lambda a: a.towers == 1, lambda a: a.towers >= 3):
            a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.vault_dress": {"v": v}}, pick)
            x = v * VOL * 59.5 * mech.hardness(p, a.faces[0]["cls"])
            want = x if a.towers == 1 else max(ch[("dress", "dress")], x)
            assert math.isclose(cw[("dress", "dress")], want)
            assert cw[("quarry", "quarry")] == ch[("quarry", "quarry")]


def test_foundations_once_on_the_first_quarry_task(fixture_cfg):
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.found": {"depth_m": 2.0}}, lambda a: a.towers >= 2)
    assert math.isclose(cw[("quarry", "found")], 113.1 * a.towers * 2.0 * 4.91)
    t1 = chunks(mw3.build_tasks(a, 1, 0, 0, True)[0])
    assert ("quarry", "found") not in t1
    q = mw3.build_tasks(a, 0, 0, 0, True)[0][0]
    fc = next(c for c in q.chunks if c.label == "found")
    assert fc.join and not fc.disc  # help can join; never discounted


def test_mortar_and_mudbrick(fixture_cfg):
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.mortar": {"m": 0.15}}, lambda a: a.towers >= 1)
    assert math.isclose(cw[("build", "build")], ch[("build", "build")] + 0.15 * VOL * 6.91)
    geom = p["stages"]["geometry"]
    sb = mw3.mudbrick_share(geom, 2.0)
    R, r, H = 6.0, 3.4, 14.0
    top = R - (R - r) * 12.0 / H
    v_top = math.pi * 2.0 / 3 * (top ** 2 + top * r + r * r)
    v_all = math.pi * 14.0 / 3 * (R * R + R * r + r * r)
    assert math.isclose(sb, v_top / v_all)
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.mudbrick": {"h_m": 2.0}}, lambda a: a.towers >= 2)
    assert math.isclose(cw[("quarry", "quarry")], ch[("quarry", "quarry")] * (1 - sb))
    assert math.isclose(cw[("dress", "dress")], ch[("dress", "dress")] * (1 - sb))
    assert math.isclose(cw[("build", "build")], ch[("build", "build")] + VOL * sb * 8.91)
    assert math.isclose(a.vf_blocks, 1 - sb)


def test_rubble_fill(fixture_cfg):
    f = 0.4
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.fill": {"f": f}}, lambda a: a.towers >= 3)
    face = a.faces[0]
    hard = mech.hardness(p, face["cls"])
    assert math.isclose(a.vf_blocks, 1 - f)
    assert math.isclose(cw[("quarry", "quarry")], (1 - f) * ch[("quarry", "quarry")] + f * VOL * 2.0)
    assert math.isclose(cw[("build", "build")], (1 - f) * ch[("build", "build")] + f * VOL * 6.29)
    web, fac = d["dress_ph_per_tower_webster"] * hard, d["facade_extra_ph_per_tower"] * hard
    assert math.isclose(cw[("dress", "dress")], (1 - f) * web + fac)  # facing extra kept whole
    rub = f * 1350.0 * mech.mass_factor(p, face["cls"])
    L = face["L"] if face["mode"] == "land" else a.faces[0]["L"]
    assert math.isclose(cw[("transport", "fillcarry")], rub * 1000 / 20 * max(L, 100) * 0.000444)
    tasks, tonnes = mw3.build_tasks(a, 0, 0, 0, True)
    assert math.isclose(tonnes, float(np.sum(a.tower_masses(0, face))) / 1000 + rub)


def test_field_clearance(fixture_cfg):
    Y, R = 50, 1500

    m, p, d, sites = w3_model(fixture_cfg, {"switch.clearance": {"Y_t_ha": Y, "R_m": R}}, seed=1)
    xy = sites[["x", "y"]].to_numpy()
    for i, a in m.agents.items():
        n_i = int(((np.hypot(*(xy - xy[i]).T)) <= R).sum())
        assert math.isclose(a.w3.clear_left, Y * math.pi * R * R / 1e4 / n_i)
    a = next(a for a in m.agents.values() if a.faces[0]["mode"] == "land" and a.faces[0]["C"] > 500)
    h = headline_model(fixture_cfg, seed=1).agents[a.idx]
    a.w3.clear_left = 0.3 * 1350.0 * a.mf_site  # budget for part of the first tower
    face = a.faces[0]
    tn = float(np.sum(a.tower_masses(0, face))) / 1000
    s = min(1.0, a.w3.clear_left / tn)
    cw = chunks(mw3.build_tasks(a, 0, 0, 0, False)[0])
    ch = chunks(h.build_tasks(0, 0, 0, True)[0])
    assert a.w3.clear_left == 0.0 or math.isclose(a.w3.clear_left, 0.3 * 1350 * a.mf_site - s * tn)
    assert math.isclose(cw[("quarry", "quarry")], ch[("quarry", "quarry")] * (1 - s) + s * VOL * 2.0)
    pieces, _ = mw3.tower_pieces(a, face, a.tower_masses(0, face))
    # S18 local carry + spec addendum 4 L3 (load_per_tonne ON, D065): + load_ph_per_t x the tonnes moved
    rate = p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0
    loc = float(np.sum(np.ceil(pieces / (30 / 0.38)))) * mech.trip_h_land(p, 0, 0) + rate * float(pieces.sum()) / 1000
    assert math.isclose(cw[("transport", "transport")], ch[("transport", "transport")] * (1 - s) + s * loc)


def test_bichrome(fixture_cfg):
    b = 0.15

    def prep(st, sites, faces):
        st.bichrome = (np.full(len(sites), 3000.0), np.full(len(sites), 400.0))

    m, p, d, _ = w3_model(fixture_cfg, {"switch.bichrome": {"b": b}}, prep=prep)
    h = headline_model(fixture_cfg)
    phi = min(1.0, 420.50277636648326 * 0.5 / VOL)
    seen = set()
    for i, a in sorted(m.agents.items()):
        face = a.faces[0]
        if face["mode"] != "land" or face["cls"] in seen:
            continue
        seen.add(face["cls"])
        cw = chunks(mw3.build_tasks(a, 0, 0, 0, True)[0])
        ch = chunks(h.agents[i].build_tasks(0, 0, 0, True)[0])
        if face["cls"] not in ("basalt", "limestone/marble"):
            assert cw == ch
            continue
        dist = 400.0 if face["cls"] == "basalt" else 3000.0
        Lc = max(p["transport"]["min_haul_flatm"], 1.3 * dist)
        ratio = min(3.0, max(1.0, face["C"] / face["L"])) if face["L"] > 0 else 1.0
        pull = 30 / (0.1 if Lc > 1000 else 0.38)
        pieces, _ = mw3.tower_pieces(a, face, a.tower_masses(0, face))
        # S23 contrast haul + spec addendum 4 L3 (load_per_tonne ON, D065): + load_ph_per_t x the tonnes moved
        rate = p["add4"]["load_ph_per_t"] if p["add4"]["load_per_tonne"] else 0.0
        contrast = float(np.sum(np.ceil(pieces / pull))) * mech.trip_h_land(p, Lc * ratio, Lc) \
            + rate * float(pieces.sum()) / 1000
        sh = b * phi
        assert math.isclose(cw[("transport", "transport")], (1 - sh) * ch[("transport", "transport")] + sh * contrast)
    assert {"basalt", "limestone/marble"} & seen


def test_ox_carts(fixture_cfg):
    c = {"min_towers": 2, "payload_t": 5.0, "men_per_wagon": 6, "loaded_ms": 0.46389, "empty_ms": 0.69444,
         "load_ph_per_t": 1.2}
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.carts": c},
                               lambda a: a.towers >= 2 and a.faces[0]["mode"] == "land" and a.faces[0]["rails"])
    face = a.faces[0]
    t = float(np.sum(a.tower_masses(0, face))) / 1000
    L = max(face["L"], p["transport"]["min_haul_flatm"])
    want = math.ceil(t / 5) * 6 * (L / 0.46389 + L / 0.69444) / 3600 + t * 1.2
    assert math.isclose(cw[("transport", "transport")], want)
    f = p["cooperation"]["relay_fractions"][1]
    l1, l2 = mw3.land_haul(a, face, None, 2, t)
    _c1, L1, _c2, L2 = face["legs"][f]
    assert math.isclose(l1, math.ceil(t / 5) * 6 * (L1 / 0.46389 + L1 / 0.69444) / 3600 + t * 0.6)
    # single towers and dry-ground faces keep the sledge
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.carts": c}, lambda a: a.towers == 1)
    assert cw[("transport", "transport")] == ch[("transport", "transport")]


def test_size_draw(fixture_cfg):
    sd = {"floor_shares": [0.58, 0.38, 0.04], "volume": [0.6, 1.0, 1.4], "height": [0.6, 1.0, 1.4]}
    m, p, d, _ = w3_model(fixture_cfg, {"switch.size_draw": sd}, seed=6)
    sh = np.array([0.58, 0.38, 0.04])
    for a in m.agents.values():
        if a.towers != 1:
            assert a.w3.vf == 1.0 and a.w3.hf == 1.0
            continue
        k = int(np.random.default_rng([6, a.uidn, 2501]).choice(3, p=sh / sh.sum()))
        assert a.w3.vf == sd["volume"][k] and a.w3.hf == sd["height"][k] and a.vf_blocks == sd["volume"][k]
    run(m)
    assert m.finished


def test_stage_rates(fixture_cfg):
    sr = {"quarry_ph_m3": {"joints_low": 17.5}, "build_ph_m3": 7.849, "facade_dress_ph_m3": 59.5}
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.stage_rates": sr},
                               lambda a: a.towers >= 3 and a.faces[0]["on_outcrop"] and a.faces[0]["mode"] == "land")
    hard = mech.hardness(p, a.faces[0]["cls"])
    assert math.isclose(cw[("quarry", "quarry")], 17.5 * VOL * hard)
    assert math.isclose(cw[("build", "build")], 7.849 * VOL)
    assert math.isclose(cw[("dress", "dress")], (10400 + 420.50277636648326 * 0.5 * 59.5) * hard)
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.stage_rates": {"build_ph_m3": 3.0934, "webster_dress_hours": 5.0}},
                               lambda a: a.towers == 2)
    assert math.isclose(cw[("dress", "dress")], 1300 * 5 * mech.hardness(p, a.faces[0]["cls"]))
    # spec addendum 4 L2 (add4.bedrock_everywhere ON, D065): off-outcrop sites quarry along joints too, so 16.3
    # quarry_ph_m3.joints_low applies to them
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.stage_rates": {"quarry_ph_m3": {"joints_low": 8.8}}},
                               lambda a: not a.faces[0]["on_outcrop"])
    assert p["add4"]["bedrock_everywhere"]
    assert math.isclose(cw[("quarry", "quarry")], 8.8 * VOL * mech.hardness(p, a.faces[0]["cls"]))
    # pre-L2 rule (add4.bedrock_everywhere false): scree sites keep the scree rate (quarry_ph_m3_scree x vol x hard)
    a, b, p, d, cw, ch = _pair(fixture_cfg, {"switch.stage_rates": {"quarry_ph_m3": {"joints_low": 8.8}},
                                             "add4.bedrock_everywhere": False},
                               lambda a: not a.faces[0]["on_outcrop"])
    assert not p["add4"]["bedrock_everywhere"]
    assert math.isclose(cw[("quarry", "quarry")],
                        p["stages"]["quarry_ph_m3_scree"] * VOL * mech.hardness(p, a.faces[0]["cls"]))
