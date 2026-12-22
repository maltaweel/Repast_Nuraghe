"""Wave-1 run-list driver (D041): parser, key support, wave-1 keys, sea-table selection, section-22 outputs."""
import copy
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import runlist as RL  # noqa: E402
from model import derived, inputs, mechanisms as mech, outputs, params  # noqa: E402

PARAMS = ROOT / "data/inputs/params/parameters_headline.yaml"


@pytest.fixture(scope="module")
def cells():
    return RL.all_cells()


# ----------------------------------------------------------------------------------------------- parser
def test_value_syntax():
    pv = RL.parse_value
    assert pv("none") is None and pv("true") is True and pv("false") is False
    assert pv("3000") == 3000 and isinstance(pv("0.0022222222"), float) and pv("1e-3") == 0.001
    assert pv("[[22.5,22.5],[75,75]]") == [[22.5, 22.5], [75, 75]]
    assert pv("{short:{load_ph_per_t:1.2},long:{load_ph_per_t:1.2}}") == {"short": {"load_ph_per_t": 1.2},
                                                                          "long": {"load_ph_per_t": 1.2}}
    assert pv("{rule:types_first,types:[Nuraghe a corridoio (protonuraghe)]}") == \
        {"rule": "types_first", "types": ["Nuraghe a corridoio (protonuraghe)"]}
    assert pv("{wall:{perimeter_by_towers:[145.0],fill:0.8}}") == {"wall": {"perimeter_by_towers": [145.0], "fill": 0.8}}
    assert pv("NID0529600") == "NID0529600" and pv("G20_system") == "G20_system"
    with pytest.raises(RL.SpecError):
        pv("[1,2")


def test_multicell_common_merge():
    c = RL.parse_overrides("COMMON{a.b=1; c.d=[1,2]} || x1{e.f=none} || x2{a.b=2}")
    assert [n for n, _ in c] == ["x1", "x2"]
    assert c[0][1] == [("a.b", 1), ("c.d", [1, 2]), ("e.f", None)]
    assert dict(c[1][1])["a.b"] == 2  # cell value after COMMON wins
    assert RL.parse_overrides("(none)") == [("", [])]


def test_all_rows_parse_and_every_key_is_supported_or_named(cells):
    rows = RL.read_rows()
    assert len(rows) == 455
    n_cells = Counter(r["run_id"] for r in rows for _ in r["cells"])
    model = [a for a in cells if a["klass"] != "prep"]
    assert len(model) == 640 and sum(1 for a in cells if a["klass"] == "prep") == 36
    multi = sorted(n for n in n_cells.values() if n > 1)
    assert multi == sorted([6, 5, 21, 6, 6, 27] + [14] * 12)
    keys = {k for r in rows for _c, pairs in r["cells"] for k, _v in pairs}
    assert len(keys) == 118  # CHECK.md section 2
    for a in model:
        assert a["klass"] in ("ready", "refused", "blocked")
        for m, sec in a["missing"]:
            assert sec not in ("undefined", "-"), (a["run_id"], a["cell"], m)  # every refusal names a mechanism
    c = RL.counts(cells)
    print("\nRUN LIST COUNTS:", json.dumps({k: c[k] for k in ("rows", "model_rows", "cells", "model_cells",
                                                              "distinct_keys", "cells_by_class",
                                                              "model_rows_by_class")}))
    for k, v in c["refusals_by_mechanism"].items():
        print(f"  refused {v['cells']:>4} cells / {v['rows']:>3} rows: {k}")


def test_ready_rows_are_the_plain_parameter_families(cells):
    ready = [a for a in cells if a["klass"] == "ready"]
    fam = Counter(a["family"] for a in ready)
    assert set(fam) <= {"headline", "population", "one_value_alternative", "leave_one_out", "phasing",
                        # wave 2 (D044): sections 3, 4 and 7
                        "help_mode", "alliance_rules", "alliance_factorial", "pre_networks", "pre_networks_grid",
                        # wave 3 (D049): sections 8-18
                        "stage_rates", "construction", "demography", "build_order", "extra_masonry", "haul_variant",
                        "maintenance", "master_masons", "food", "levy", "single_site",
                        # engine B (D050): sections 19-20
                        "daybased_baseline", "daybased_cooperation", "daybased_literature", "daybased_parameter_ends"}
    assert fam["population"] == 30 and fam["headline"] == 2 and fam["phasing"] == 2
    for a in ready:
        assert a["p"] is not None and not a["missing"]
        # every override is applied
        if a.get("engine") == "b":  # engine B keys are resolved by model_b.params (tests/test_wave3_runlist.py)
            continue
        for k, v in a["overrides"].items():  # a switch dict may gain a sub-key set by another key (wave 3)
            got = RL._get(a["p"], k)
            assert (v.items() <= got.items()) if isinstance(v, dict) else got == v
    blocked = {a["run_id"] for a in cells if a["klass"] == "blocked"}
    assert blocked <= {"R308"} | {a["run_id"] for a in cells if a.get("blocked", "").startswith("tower-formula")}


def test_refusals_match_sections(cells):
    by = {(a["run_id"], a["cell"]): a for a in cells}
    secs = lambda rid, cell="": {s for _m, s in by[(rid, cell)]["missing"]}  # noqa: E731
    assert not secs("R056")  # engine B (D050)
    # wave 3 (D049): sections 8-18 are implemented
    assert not secs("R005") and not secs("R008") and not secs("R245", "single_site_lift_stair_crew10")
    # wave 2 (D044): sections 3, 4 and 7 are implemented
    assert not secs("R164", "P_G50_hub_sea5kn") and not secs("R366", "rules_A2_trust_phased_P10")


# ----------------------------------------------------------------------------------------------- overrides
def _p(**ov):
    p = params.load_yaml(PARAMS)
    for k, v in ov.items():
        params._set_dotted(p, k.replace("__", "."), v)
    return p


def test_every_parameter_file_key_can_be_overridden_nested():
    p0 = params.load_yaml(PARAMS)

    def leaves(d, pre=""):
        for k, v in d.items():
            key = f"{pre}{k}"
            yield key
            if isinstance(v, dict):
                yield from leaves(v, key + ".")
    n = 0
    for key in leaves(p0):
        p = copy.deepcopy(p0)
        params._set_dotted(p, key, "SENTINEL")
        assert RL._get(p, key) == "SENTINEL"
        n += 1
    assert n > 150
    p = copy.deepcopy(p0)
    params._set_dotted(p, "cooperation.join_hands_per_block", {"quarry": 6})  # a dict replaces the whole value
    assert p["cooperation"]["join_hands_per_block"] == {"quarry": 6}
    with pytest.raises(KeyError):
        params._set_dotted(p, "time.not_a_key", 1)
    params._set_dotted(p, "time.start_rate", 0.5)  # defined in SCENARIOS.md section 2
    assert p["time"]["start_rate"] == 0.5


def test_phase_frac_cohorts():
    for frac, k in ((0.1, 10), (0.2, 5), (1, 1)):
        p = _p(time__phase_frac=frac)
        coh = mech.cohorts(3, p, 1003)
        assert sorted(set(coh)) == list(range(k))
        order = np.random.default_rng([3, 4242]).permutation(1003)
        for j in range(k):
            assert set(np.nonzero(coh == j)[0]) == set(order[(j * 1003) // k:((j + 1) * 1003) // k])
    assert derived.compute(_p(time__phase_frac=None))["n_phases"] is None


def test_population_ceiling_none_and_fixed_builders():
    p = _p(work_party__population_ceiling=None)
    res, k, sc = mech.apply_population_ceiling(p, 1, [1] * 3, [1e6, 2e6, 3e6])
    assert res == [1e6, 2e6, 3e6] and k == 0 and not sc
    p = _p(work_party__builders_rule="fixed", work_party__builders_fixed=20)
    assert mech.builders_from_residents(p, 3.0) == 20
    with pytest.raises(NotImplementedError):
        mech.builders_from_residents(_p(work_party__builders_rule="tower_formula"), 3.0)


def test_webster_day_fix_false():
    d1 = derived.compute(_p())
    d0 = derived.compute(_p(stages__webster_day_fix=False, time__hours_per_day=6))
    assert d1["quarry_ph_per_tower_webster"] == 500 * 5
    assert d0["quarry_ph_per_tower_webster"] == 500 * 6 and d0["dress_ph_per_tower_webster"] == 1300 * 6
    assert d0["build_ph_per_tower"] == 700 * 6 * 0.5


# ----------------------------------------------------------------------------------------------- model runs
def _run(cfg, ov, seed=1):
    from conftest import build_model
    m = build_model(cfg, seed=seed, overrides=ov)
    m.run()
    return m


def test_unphased_start_rule(fixture_cfg):
    m = _run(fixture_cfg, {"time.phase_frac": None, "time.start_rate_used": True, "time.start_rate": 0.06,
                           "work_party.population_ceiling": None})
    n = m.n
    order = np.random.default_rng([1, 99991]).permutation(n)
    starts = np.array([m.agents[i].start_season for i in range(n)])
    acc, k_prev = 0.0, 0
    for s in range(int(starts.max()) + 1):
        acc += 0.06 * n
        k = min(n, int(acc + 1e-9))
        assert set(order[k_prev:k]) == set(np.nonzero(starts == s)[0])
        k_prev = k
    assert m.finished and all(m.agents[i].finish_season >= m.agents[i].start_season for i in range(n))
    assert all(m.agents[i].cohort == -1 for i in range(n))


def test_start_rate_one_starts_all_in_first_season(fixture_cfg):
    m = _run(fixture_cfg, {"time.phase_frac": None, "time.start_rate_used": True, "time.start_rate": 1,
                           "work_party.population_ceiling": None})
    assert {a.start_season for a in m.agents.values()} == {0}


def test_unphased_refuses_demography_and_ceiling(fixture_cfg):
    with pytest.raises(NotImplementedError):
        _run(fixture_cfg, {"time.phase_frac": None, "time.start_rate_used": False})
    with pytest.raises(NotImplementedError):
        _run(fixture_cfg, {"time.phase_frac": None, "time.start_rate_used": True, "time.start_rate": 0.1})


def test_phase_one_and_max_seasons(fixture_cfg):
    m = _run(fixture_cfg, {"time.phase_frac": 1})
    assert {a.start_season for a in m.agents.values()} == {0} and m.finished
    # addendum 2026-11-07j: a run that reaches max_seasons with towers under way is an error, not a result
    with pytest.raises(RuntimeError, match="max_seasons"):
        _run(fixture_cfg, {"time.max_seasons": 3})


def test_s22_outputs_and_finish_day(fixture_cfg, tmp_path):
    assert outputs.finish_day(0, 0.3, 90) == 0 and outputs.finish_day(2, 90.0, 90) == 269
    assert outputs.finish_day(1, 4.0, 40) == 43 and outputs.finish_day(-1, 0.0, 90) == -1
    m = _run(fixture_cfg, {"time.season_days": 40})
    res = m.gather_results()
    isl = outputs.write_seed(tmp_path, 1, "sig", m, res, m.n, {"scenario": "t"})
    s = pd.read_csv(tmp_path / "seed_001/sites_s22.csv")
    old = pd.read_csv(tmp_path / "seed_001/sites.csv")
    assert "mh_received" not in old  # sites.csv keeps its columns
    assert np.allclose(s["mh_total"], s["mh_own"] + s["mh_received"])
    assert np.allclose(s["mh_received"], old["mh_by_helpers"]) and np.allclose(s["mh_walk"], old["mh_helper_walk"])
    assert (s["start_day"] == s["start_season"] * 40).all()
    assert ((s["finish_day"] >= s["finish_season"] * 40) & (s["finish_day"] < (s["finish_season"] + 1) * 40)).all()
    assert (s["phase"] == old["cohort"]).all()
    assert (s["tonnes"] >= 1350 * s["TWR_N"] * 0.99).all()
    j = json.loads((tmp_path / "seed_001/island_s22.json").read_text())
    assert j["island_time"] == (s["finish_day"].max() + 1) / 90  # 90 fixed although season_days = 40
    assert math.isclose(j["island_mh"], isl["total_mh"])


# ----------------------------------------------------------------------------------------------- sea tables
def test_sea_table_selection(cells):
    readme = {"R421": "headline/sites_haul_sea4kn.csv", "R422": "headline/sites_haul_sea5kn.csv",
              "R423": "headline/sites_haul_sea6kn.csv", "R298": "alt_sea067/sites_haul_sea0.67kn.csv",
              "R099": "pull125/sites_haul_sea2kn.csv", "R081": "loo_drag/sites_haul_sea2kn.csv",
              "R002": "headline/sites_haul_sea2kn.csv"}
    by = {a["run_id"]: a for a in cells if not a["cell"]}
    for rid, f in readme.items():
        a = by[rid]
        assert a["sea_tables"] == f"data/inputs/sea_sets_v15b/{f}"  # D058: clean set reads v15
        paths = inputs.apply_scenario_paths(inputs.model_paths(inputs.load_config(ROOT / "config.yaml")),
                                            RL.scenario_dict(a), a["p"], ROOT)
        assert paths["sea_sites_csv"] == ROOT / a["sea_tables"]
        assert paths["people_sea_csv"].name.startswith("people_sea") and paths["people_sea_csv"].exists()
    for a in cells:
        if a["klass"] == "ready":
            if a["p"]["sea"]["sea_kn"] is None:  # wave 2: sea.sea_kn=none rows (section 3) have no sea table
                assert not a["sea_tables"]
            else:
                assert a["sea_tables"] and RL.fmt_kn(a["p"]["sea"]["sea_kn"]) + "kn.csv" in a["sea_tables"]


def test_sea_sets_v15_mapping():
    """D058: every sea cell of the run list reads the v15 sets (min_haul_flatm 15); the listed sea_sets/ names
    map to the same set and file name; without the config key the listed path is kept (release_* snapshots);
    the bytes are the ones in SHA256SUMS.txt."""
    import hashlib
    cfg = inputs.load_config(ROOT / "config.yaml")
    assert inputs.sea_sets_rel("data/inputs/sea_sets/headline/sites_haul_sea2kn.csv", cfg) == \
        "data/inputs/sea_sets_v15b/headline/sites_haul_sea2kn.csv"
    assert inputs.sea_sets_rel("data/inputs/sea_sets/x/sites_haul_sea2kn.csv", {"model": {}}) == \
        "data/inputs/sea_sets/x/sites_haul_sea2kn.csv"
    assert inputs.sea_sets_rel("", cfg) == ""
    d = ROOT / "data/inputs/sea_sets_v15b"
    sums = dict(reversed(l.split(None, 1)) for l in (d / "SHA256SUMS.txt").read_text().splitlines() if l.strip())
    sums = {k.strip().lstrip("*").removeprefix("./"): v for k, v in sums.items()}
    for a in RL.all_cells():
        if a["klass"] == "ready" and a["sea_tables"]:
            rel = a["sea_tables"].removeprefix("data/inputs/sea_sets_v15b/")
            assert rel != a["sea_tables"], a["run_id"]
            assert hashlib.sha256((d / rel).read_bytes()).hexdigest() == sums[rel]
    m = inputs.model_paths(cfg)
    assert m["sea_sites_csv"] == d / "headline/sites_haul_sea2kn.csv"
    assert m["people_sea_csv"] == d / "headline/people_sea2kn.csv.gz"


def test_sea_kn_mismatch_and_none():
    cfg = inputs.load_config(ROOT / "config.yaml")
    base = inputs.model_paths(cfg)
    with pytest.raises(ValueError):
        inputs.apply_scenario_paths(base, {"sea_tables": "data/inputs/sea_sets/headline/sites_haul_sea5kn.csv"},
                                    _p(), ROOT)
    for scen, p in (({"sea_tables": ""}, _p()), ({}, _p(sea__sea_kn=None)),
                    ({"sea_tables": "data/inputs/sea_sets/headline/sites_haul_sea2kn.csv"}, _p(sea__sea_kn=None))):
        paths = inputs.apply_scenario_paths(base, scen, p, ROOT)
        assert paths["no_sea"] and paths["sea_sites_csv"] is None and paths["people_sea_csv"] is None
        ref = pd.read_csv(ROOT / "data/inputs/sea_sets_v15b/headline/sites_haul_sea2kn.csv")
        uids = list(ref.loc[ref["mode"] == "sea", "UID"][:5])
        faces, src = inputs.load_faces(p, paths, uids)
        assert src == "site_faces.parquet[land]+no_sea"
        assert all(f["mode"] == "land" for u in uids for f in faces[u])


def test_no_sea_drops_helper_sea_trips(fixture_cfg, tmp_path):
    cfg = inputs.load_config(fixture_cfg)
    paths = inputs.model_paths(cfg)
    sites, _ = inputs.load_sites(paths)
    p = _p()
    nb = pd.read_parquet(Path(cfg["_root"]) / "data/processed/site_neighbours.parquet").head(5)
    ppl = tmp_path / "people_sea2kn.csv.gz"
    pd.DataFrame({"src_UID": nb.UID_a, "kind": "x", "tgt_UID": nb.UID_b, "kx": 0, "ky": 0, "t_sea_h": 1e-4,
                  "t_walk_h": nb.walk_h}).to_csv(ppl, index=False)
    paths["people_sea_csv"] = ppl
    with_sea, _ = inputs.load_neighbours(p, paths, sites)
    paths["no_sea"] = True
    no_sea, _ = inputs.load_neighbours(p, paths, sites)
    df = pd.read_parquet(Path(cfg["_root"]) / "data/processed/site_neighbours.parquet")
    d = {(a, b): w for a, b, w in zip(df.UID_a, df.UID_b, df.walk_h)}
    assert any(th < d.get((u, v), d.get((v, u))) for u in with_sea for v, _dk, th in with_sea[u])
    for u in no_sea:
        for v, _dk, th in no_sea[u]:
            assert th == d.get((u, v), d.get((v, u)))


def test_reduced_pull_rows_charge_boat_factor_half(cells):
    by = {a["run_id"]: a for a in cells if not a["cell"]}
    for rid, pull in (("R099", 42.4882), ("R249", 66.6667), ("R251", 126.6667), ("R413", 60.333)):
        a = by[rid]
        d = derived.compute(a["p"])
        assert d["boat_factor"] == 0.5  # charged: crew x sea.boat_pull_kg_per_person / payload
        ref = pd.read_csv(ROOT / a["sea_tables"])
        sea = ref[ref["mode"] == "sea"]
        faces = inputs.load_reference_sea_faces(ROOT / a["sea_tables"], set(sea["UID"]))
        assert set(faces) == set(sea["UID"])  # mode taken from the file as it is
        # the file's sea_trip_h was made with the builder's factor crew x pull / payload (section 17)
        bf_builder = a["p"]["sea"]["crew"] * pull / a["p"]["sea"]["payload_kg"]
        p_b = _sea_build_params(a)
        p_b["sea"]["boat_pull_kg_per_person"] = pull
        d_b = derived.compute(p_b)
        assert math.isclose(d_b["boat_factor"], bf_builder)
        for u, f in faces.items():
            t_file = f["ref_sea_trip_h"]
            assert math.isclose(mech.trip_h_sea(p_b, d_b, f["C1"], f["L1"], f["C2"], f["L2"], f["sea_km"]), t_file,
                                rel_tol=1e-9)


def _sea_build_params(a):
    """The row's parameters at the minimum haul its provided sea set was built with. D058: the clean set reads the
    v15 sets (built at min_haul_flatm 15 = ADD-2; alt_minhaul200/210/300 at their own floors), so the run's own
    resolved parameters must reproduce every file's sea_trip_h exactly: no build-value substitution any more."""
    return copy.deepcopy(a["p"])


def test_other_sets_reproduce_file_trip_with_run_parameters(cells):
    by = {a["run_id"]: a for a in cells if not a["cell"]}
    for rid in ("R081", "R087", "R108", "R272", "R296", "R298", "R395", "R421", "R422", "R423", "R270"):
        a = by[rid]
        pb = _sea_build_params(a)
        d = derived.compute(pb)
        ref = pd.read_csv(ROOT / a["sea_tables"])
        faces = inputs.load_reference_sea_faces(ROOT / a["sea_tables"], set(ref["UID"]))
        for f in faces.values():
            t = mech.trip_h_sea(pb, d, f["C1"], f["L1"], f["C2"], f["L2"], f["sea_km"])
            assert abs(t - f["ref_sea_trip_h"]) < 1e-9, rid


# ----------------------------------------------------------------------------------------------- derived tables
def test_face_table_dependence(cells):
    """C39-faces (D045): the face set is the k cheapest by mu-0.3 cost, so speed / min-haul rows use the headline
    table (the C34 per-speed variants are withdrawn); face-table keys proper still refuse a mismatched table."""
    by = {a["run_id"]: a for a in cells if not a["cell"]}
    for rid in ("R081", "R087", "R097", "R101", "R103", "R247", "R272", "R274", "R276", "R278", "R280", "R391",
                "R393", "R399", "R395", "R397", "R099", "R105", "R298", "R003", "R260"):
        assert by[rid]["faces_parquet"] is None, rid
    # no per-speed fv_ variants; the approved stones7 table (R308, once data/processed/stones7/APPROVED exists) is
    # the only other face table a ready cell may use
    assert set(RL.counts(cells)["face_variants"]) <= {"stones7"}
    assert "stones7" in str(by["R308"]["faces_parquet"])
    faces = inputs.model_paths(inputs.load_config(ROOT / "config.yaml"))["site_faces"]
    for kw in ({"transport__drag_speed_ms": 0.6}, {"transport__return_walk_ms": 1.4},
               {"transport__min_haul_flatm": 300}, {"transport__load_unload_h": 0.5}):
        inputs.check_face_table(_p(**kw), _p(), faces)
    for kw in ({"transport__k_quarries": 4}, {"transport__long_min_haul_m": 2000}):
        with pytest.raises(ValueError):
            inputs.check_face_table(_p(**kw), _p(), faces)


def test_neighbour_walk_rescale_and_radius(fixture_cfg):
    cfg = inputs.load_config(fixture_cfg)
    paths = inputs.model_paths(cfg)
    paths["no_sea"] = True
    sites, _ = inputs.load_sites(paths)
    p0 = _p()
    a, _ = inputs.load_neighbours(p0, paths, sites, p_built=p0)
    b, _ = inputs.load_neighbours(_p(transport__return_walk_ms=0.83), paths, sites, p_built=p0)
    for u in a:
        for (v, dk, th), (v2, dk2, th2) in zip(a[u], b[u]):
            assert v == v2 and math.isclose(th2, dk * 1000 / 0.83 / 3600, rel_tol=1e-12)
    with pytest.raises(ValueError):
        inputs.load_neighbours(_p(cooperation__R_m=20000.0), paths, sites, p_built=p0)


def test_scenario_file_roundtrip(cells, tmp_path):
    by = {a["run_id"]: a for a in cells if not a["cell"]}
    for rid in ("R003", "R099", "R387", "R283"):
        a = by[rid]
        f = tmp_path / f"{rid}.yaml"
        f.write_text(yaml.safe_dump(RL.scenario_dict(a), sort_keys=False))
        p, scen = params.resolve(PARAMS, f)
        assert p == a["p"]
