"""Outputs and run signature (INTERFACE part B); aggregates across seeds (CSV + GPKG)."""
import json

import pandas as pd

from test_model_determinism import _run


def test_outputs_and_aggregate(fixture_cfg, tmp_path):
    from model import aggregate
    out = tmp_path / "o"
    _run(fixture_cfg, out)
    sig = json.loads((out / "signature.json").read_text())["run_signature"]
    for s in ("seed_001", "seed_002"):
        st = pd.read_csv(out / s / "sites.csv")
        for c in ["mh_quarry", "mh_dress", "mh_transport", "mh_build", "mh_lift", "mh_setup", "mh_split",
                  "mh_helper_walk", "start_season", "finish_season", "years", "residents", "builders", "cohort"]:
            assert c in st
        assert (st["run_signature"] == sig).all()
        h = pd.read_csv(out / s / "helpers.csv")
        assert list(h.columns[:3]) == ["helper_UID", "owner_UID", "stage"] and (h["run_signature"] == sig).all()
        assert abs(h[["mh_work", "mh_walk"]].to_numpy().sum() - st["mh_by_helpers"].sum()) < 1e-6 * st["mh_total"].sum()
        tr = pd.read_csv(out / s / "trust.csv")
        assert {"UID_a", "UID_b", "trust_ab", "trust_ba", "alliance"} <= set(tr.columns)
        isl = json.loads((out / s / "island.json").read_text())
        assert isl["run_signature"] == sig
        assert abs(isl["total_mh"] - st["mh_total"].sum()) < 1e-6 * isl["total_mh"]
        for k in ["seasons_to_finish_all", "mean_years_per_nuraghe", "residents_total", "builders_total",
                  "per_cohort", "pct_nuraghi_in_simulation"]:
            assert k in isl
    agg = aggregate.aggregate(out, fixture_cfg)
    a = pd.read_csv(out / "aggregate_sites.csv")
    assert len(a) == 40 and (a["n_seeds"] == 2).all()
    assert (a["mh_total_min"] <= a["mh_total_mean"]).all() and (a["mh_total_mean"] <= a["mh_total_max"]).all()
    import geopandas as gpd
    g = gpd.read_file(out / "aggregate_sites.gpkg", layer="sites")
    assert len(g) == 40 and g.crs.to_epsg() == 25832
