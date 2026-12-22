"""ADD-4 L4, engine B: "the choice between a land face and a sea face is made on the same cost the model charges".
Engine B makes no land/sea face choice: a site's sea mode and per-crew sea trip are read from the row's provided sea
table (SCENARIOS.md 19.6 "sites whose sea-table mode is sea use the sea trip of section 6"; section 21, SC:911-912
"provided, not built ... Do not rebuild sea routes"), and its crews keep the 19.6 pull of the scenario's mu. The rule
therefore lives in the sea tables (sea_sets_v16 from the supervisor). The flag add4.sea_priced_as_charged is
accepted and validated for cross-engine rows and has no effect in engine B (OFF and ON give the same site specs)."""
import pandas as pd
import pytest

from engineb_helpers import ROOT, resolve
from model_b import haul

ST = "data/inputs/sea_sets_v15b/headline/sites_haul_sea5kn.csv"


@pytest.fixture(scope="module")
def sites():
    from model_b.run import load_sites
    s = load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})
    sea = pd.read_csv(ROOT / ST)
    keep = set(sea.loc[sea["mode"] == "sea", "UID"].head(10)) | set(s["UID"].head(20))
    return s[s["UID"].isin(keep)].reset_index(drop=True)


def test_flag_default_off_and_validated(tmp_path):
    p, _ = resolve(tmp_path, {}, name="d")
    assert p["add4"]["sea_priced_as_charged"] is False
    with pytest.raises(ValueError):
        resolve(tmp_path, {"add4.sea_priced_as_charged": "yes"}, name="bad")
    with pytest.raises(KeyError):
        resolve(tmp_path, {"add4.no_such_flag": True}, name="bad2")


def test_flag_on_and_off_give_the_same_engine_b_specs(tmp_path, sites):
    out = []
    for flag in (False, True):
        p, _ = resolve(tmp_path, {"sea.sea_kn": 5, "add4.sea_priced_as_charged": flag}, name=f"s{flag}",
                       sea_tables=ST)
        out.append(haul.site_specs(p, sites, ROOT / ST)[0])
    assert out[0]["sea"].sum() == 10
    pd.testing.assert_frame_equal(out[0], out[1])
