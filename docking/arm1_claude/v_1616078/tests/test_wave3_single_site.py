"""Wave 3 (D049): single-site runs, SCENARIOS.md section 18: sites=NID0529600, unphased start_rate 1, fixed builders,
lift override stair | lever | ramp, and the spiral / straight ramp cells = stair + switch.lift_ramp (21 cells)."""
import math
import sys

from conftest import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import runlist as RL  # noqa: E402

from model import wave3 as mw3  # noqa: E402


def _model_one_site(cfg, ov, seed=1):
    from mpi4py import MPI
    from model import derived, inputs
    from model.sim import Model
    from test_wave3_helpers import w3_params
    p = w3_params(ov)
    d = derived.compute(p)
    paths = inputs.model_paths(inputs.load_config(cfg))
    allsites, _ = inputs.load_sites(paths)
    uid = allsites.loc[allsites["TWR_N"] == 3, "UID"].iloc[0]
    sites, _ = inputs.load_sites(paths, [uid])
    faces, _ = inputs.load_faces(p, paths, [uid])
    nb, _ = inputs.load_neighbours(p, paths, sites)
    return Model(MPI.COMM_WORLD, p, d, sites, faces, nb, seed, {"w3": mw3.W3Static(p, sites, read=False)}), p


def test_21_cells_resolve():
    r, cs = RL._select("R245")
    assert len(cs) == 21 and all(c["klass"] == "ready" for c in cs)
    lifts = {(c["p"]["stages"]["lift_override"], (c["p"].get("switch") or {}).get("lift_ramp", {}).get("h_m"),
              c["p"]["work_party"]["builders_fixed"]) for c in cs}
    assert len(lifts) == 21
    assert all(c["sites"] == ["NID0529600"] and c["p"]["time"]["start_rate"] == 1 for c in cs)


def test_one_site_cells_run(fixture_cfg):
    from test_wave3_helpers import run
    common = {"work_party.population_ceiling": None, "time.phase_frac": None, "time.start_rate_used": True,
              "time.start_rate": 1, "work_party.builders_rule": "fixed"}
    out = {}
    for lift in ("stair", "lever", "ramp"):
        for c in (10, 40):
            m, p = _model_one_site(fixture_cfg, dict(common, **{"work_party.builders_fixed": c,
                                                                 "stages.lift_override": lift}))
            (r,), _e, _t = run(m)
            assert r["builders"] == c and r["start_season"] == 0 and r["n_help_received"] == 0 and m.finished
            out[(lift, c)] = r
    assert math.isclose(out[("ramp", 10)]["mh_lift"], 3 * 0.5 * 70 * 14 * 3 * 13.0208, rel_tol=1e-6)
    assert out[("lever", 10)]["mh_lift"] > out[("stair", 10)]["mh_lift"]
    assert out[("stair", 40)]["finish_season"] < out[("stair", 10)]["finish_season"]
