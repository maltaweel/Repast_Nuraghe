"""OP085 B4 (D056): realistic rules take quarry joints_low / scree from the on-outcrop flag of the CHOSEN row
(SCENARIOS.md 19.6, SC:881 "Quarry: joints_low if the site is on its outcrop (from the chosen row), else scree"),
and the density class from the same row (B11). The engine-B haul rows (site_haul.csv and the lcp tables) define
on-outcrop by STONE_RULE.md rule 3 (an outcrop claims a cell if it covers the cell centre): NID9220200's cell is
an acid-volcanic cell of its own stone set, so it is on-outcrop in the chosen row. The v15 sea table's
on_outcrop = False for it (haul 0 at the same cell) was the reference's value in a table SC:881 does not name for
these rows (they have no sea); recorded as a difference, not followed (rebuttal of the NID9220200 part). The v15b
sea tables (D061, on-outcrop stone rule) carry True, as the chosen row."""
import numpy as np
import pandas as pd
import pytest

from engineb_helpers import ROOT, resolve
from model_b import haul

UID = "NID9220200"


@pytest.fixture(scope="module")
def sites():
    from model_b.run import load_sites
    return load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})


def spec(tmp_path, sites, rules):
    p, _ = resolve(tmp_path, {"daybased.lit_rules": rules}, family="daybased_literature", name=rules)
    return haul.site_specs(p, sites)[0].set_index("UID"), p


@pytest.mark.parametrize("rules", ["realistic", "realistic_oxen"])
def test_on_outcrop_and_class_from_the_chosen_row(tmp_path, sites, rules):
    s, p = spec(tmp_path, sites, rules)
    t38 = pd.read_csv(ROOT / "data/processed/engineb/haul_lcp_mu038.csv").set_index("UID").reindex(s.index)
    long_ = t38["L"] > 1000.0
    if rules == "realistic":
        chosen = pd.read_csv(ROOT / "data/processed/engineb/haul_lcp_mu01.csv").set_index("UID").reindex(s.index)
    else:
        h = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID").reindex(s.index)
        chosen = pd.DataFrame({"cls": h["source_class"].astype(str),
                               "on_outcrop": h["flag"].astype(str).str.startswith("on_own_outcrop")})
    want_on = np.where(long_, chosen["on_outcrop"].astype(bool), t38["on_outcrop"].astype(bool))
    want_cls = np.where(long_, chosen["cls"].fillna("").astype(str), t38["cls"].fillna("").astype(str))
    assert np.array_equal(s["on_outcrop"].to_numpy(), want_on)
    assert np.array_equal(s["cls"].astype(str).to_numpy(), want_cls)
    if rules == "realistic":  # some long sites change class with the mu 0.1 search (density follows the row)
        base = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID").reindex(s.index)["source_class"]
        assert ((s["cls"] != base.astype(str)) & long_).sum() > 0


def test_NID9220200_on_outcrop_joints_low(tmp_path, sites):
    s, p = spec(tmp_path, sites, "realistic")
    h = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID")
    assert h.at[UID, "flag"] == "on_own_outcrop" and h.at[UID, "path_len_m"] == 0
    assert bool(s.at[UID, "on_outcrop"]) and s.at[UID, "cls"] == "acid volcanic"
    st = p["stages"]
    vol = 1350.0 * 1000.0 / 2386.0
    assert s.at[UID, "q"] == pytest.approx(st["quarry_ph_m3_joints_low"] * vol * s.at[UID, "hard"])
    # D061 (v15b sea tables, on-outcrop stone rule): the provided v15b sea tables now agree with the chosen row
    # (on_outcrop True at every sea speed); the v15 tables had the differing reference flag (False)
    for kn in (2, 4, 5, 6):
        sea = pd.read_csv(ROOT / f"data/inputs/sea_sets_v15b/headline/sites_haul_sea{kn}kn.csv").set_index("UID")
        assert bool(sea.at[UID, "on_outcrop"]) and sea.at[UID, "haul_flatm"] == 0
    v15 = pd.read_csv(ROOT / "data/inputs/sea_sets_v15/headline/sites_haul_sea5kn.csv").set_index("UID")
    assert not v15.at[UID, "on_outcrop"] and v15.at[UID, "haul_flatm"] == 0
