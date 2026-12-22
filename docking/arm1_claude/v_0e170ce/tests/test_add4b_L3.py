"""ADD-4 L3, engine B: load + unload labour = load_ph_per_t (1.2) x tonnes moved on the trip, independent of the
crew; the per-crew-member load_unload_h (19.6 trip, SC:855) is 0. The crew that drags the piece does the loading:
its trip lasts trip + load_mh / people and books people x trip + load_mh. A row that sets its own
transport.load_unload_h keeps its per-crew loading and gets no per-tonne loading. Flag add4.load_per_tonne
(default OFF = 0.25 h per crew member in the trip, no per-tonne loading, exactly as before ADD-4)."""
import numpy as np
import pytest

from engineb_helpers import resolve, synthetic_sites, synthetic_spec
from model_b import site as S
from model_b.sim import IslandB

E_I, E_F = np.zeros(0, dtype=np.int64), np.zeros(0)


ON = {"add4.load_per_tonne": True}


def test_flag_off_is_the_old_loading(tmp_path):
    from model_b.params import load_ph_per_t
    p, _ = resolve(tmp_path, {}, name="off")
    assert p["add4"]["load_per_tonne"] is False
    assert p["transport"]["load_unload_h"] == 0.25 and load_ph_per_t(p) == 0.0
    # the island kernel books crew x trip only: identical to the pre-ADD-4 kernel (S.simulate)
    out = []
    for rate in (0.0, 1.2):
        q, _ = resolve(tmp_path, {"daybased.p_coop": 1, "transport.load_ph_per_t": rate}, name=f"o{rate}")
        r = IslandB(q, synthetic_spec(1, trip=0.3, pool_q=200.0), synthetic_sites(1), 11).run().runs[0]
        out.append((r.mh_tr, r.t_fin))
    assert out[0] == out[1]
    crew = np.array([4, 1, 3], dtype=np.int64)
    mass = np.array([2000.0, 500.0, 1500.0])
    old = S.simulate(crew, mass, 1.0, np.array([5], dtype=np.int64), 2, 50.0, 0.0, E_F, E_I, 1e9, E_I, E_F, E_I)
    new = S.simulate_load(crew, mass, 1.0, np.zeros(3), np.array([5], dtype=np.int64), 2, 50.0, 0.0, E_F, E_I, 1e9,
                          E_I, E_F, E_I)
    assert old == new


@pytest.mark.skip(reason="D066: L2/L3 are inert in engine B (the lead, 5 Nov); the ON path is unreachable, see test_add4b_D066_inert.py")
def test_resolved_loading(tmp_path):
    p, _ = resolve(tmp_path, ON, name="d")
    assert p["transport"]["load_unload_h"] == 0.0 and p["transport"]["load_ph_per_t"] == 1.2
    p, _ = resolve(tmp_path, {**ON, "transport.load_unload_h": 0.5}, name="own")
    assert p["transport"]["load_unload_h"] == 0.5 and p["transport"]["load_ph_per_t"] == 0.0
    p, _ = resolve(tmp_path, {**ON, "transport.load_ph_per_t": 2.0}, name="own2")
    assert p["transport"]["load_ph_per_t"] == 2.0 and p["transport"]["load_unload_h"] == 0.0


def kernel(crew, mass, hh, n_coop, trip=1.0, rate=1.2):
    crew = np.asarray(crew, dtype=np.int64)
    mass = np.asarray(mass, dtype=float)
    lj, lt, lw = np.zeros(len(crew), np.int64), np.zeros(len(crew)), np.zeros(len(crew), np.int64)
    out = S.simulate_load(crew, mass, trip, rate * mass / 1000.0, np.asarray(hh, dtype=np.int64), n_coop, 0.0, 0.0,
                          E_F, E_I, 1e9, lj, lt, lw)
    return out, lj, lt, lw


def test_loading_mh_is_per_tonne_not_per_crew():
    mass = [2000.0, 500.0, 1500.0]
    crew = [4, 1, 3]
    # all cooperators: people = crew
    (t, mh, fin, _, _), *_ = kernel(crew, mass, [], 8)
    assert fin and mh == pytest.approx(sum(crew) * 1.0 + 1.2 * 4.0)
    # one household of 5 drags everything with all its members: crew-hours change, loading MH does not
    (t2, mh2, fin2, _, _), *_ = kernel(crew, mass, [5], 0)
    assert fin2 and mh2 == pytest.approx(3 * 5 * 1.0 + 1.2 * 4.0)


def test_loading_takes_crew_time():
    (t, mh, fin, _, _), lj, lt, lw = kernel([4], [2000.0], [], 4, trip=1.0)
    assert t == pytest.approx(1.0 + 1.2 * 2.0 / 4)


@pytest.mark.skip(reason="D066: L2/L3 are inert in engine B (the lead, 5 Nov); the ON path is unreachable, see test_add4b_D066_inert.py")
def test_island_transport_mh_gains_exactly_the_tonnage_loading(tmp_path):
    out = []
    for rate in (0.0, 1.2):
        p, _ = resolve(tmp_path, {**ON, "daybased.p_coop": 1, "transport.load_ph_per_t": rate}, name=f"r{rate}")
        r = IslandB(p, synthetic_spec(1, trip=0.3, pool_q=200.0), synthetic_sites(1), 11).run().runs[0]
        out.append(r)
    assert out[1].mh_tr - out[0].mh_tr == pytest.approx(1.2 * out[0].stone_kg / 1000.0)


@pytest.mark.skip(reason="D066: L2/L3 are inert in engine B (the lead, 5 Nov); the ON path is unreachable, see test_add4b_D066_inert.py")
def test_trip_has_no_per_crew_loading(tmp_path):
    from model_b import haul
    from model_b.run import load_sites
    sites = load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}}).head(30)
    p, _ = resolve(tmp_path, ON, name="t")
    s = haul.site_specs(p, sites)[0]
    assert np.allclose(s["trip"], np.maximum(s["C"], 15) / 0.27 / 3600 + np.maximum(s["L"], 15) / 1.39 / 3600)
    p, _ = resolve(tmp_path, {**ON, "transport.load_unload_h": 0.25}, name="t2")
    s2 = haul.site_specs(p, sites)[0]
    assert np.allclose(s2["trip"] - s["trip"], 0.25)
