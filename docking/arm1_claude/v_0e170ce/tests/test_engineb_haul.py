"""Engine B 19.6 haul tables, trip per crew, pull, realistic rules, oxen trip, onsite, sea."""
import json

import numpy as np
import pandas as pd
import pytest

from engineb_helpers import ROOT, resolve
from model_b import haul
from model_b.params import sha256_file


@pytest.fixture(scope="module")
def sites():
    from model_b.run import load_sites
    return load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})


def spec_for(tmp_path, sites, ov, name="h", sea=None, **kw):
    p, _ = resolve(tmp_path, ov, family="daybased_literature", name=name, **kw)
    return haul.site_specs(p, sites, sea)[0], p


MH = 15.0  # ADD-2 (D057): engine B's resolved transport.min_haul_flatm (model_b/constants.yaml addenda)


def trip(C, L, v=0.27, w=1.39, lu=0.25, mh=MH):
    return np.maximum(C, mh) / v / 3600 + np.maximum(L, mh) / w / 3600 + lu


def test_base_row_is_site_haul_and_matches_reference_land_haul(tmp_path, sites):
    s, _ = spec_for(tmp_path, sites, {})
    h = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID").reindex(sites["UID"])
    # D057: the UNFLOORED cost (haul_raw_flatm; D024 overrides 0); site_haul.csv's haul_flatm is floored at 100
    raw = h["haul_raw_flatm"].fillna(0.0).where(~h["flag"].astype(str).str.contains("override"), 0.0)
    assert np.array_equal(s["C"].to_numpy(), raw.to_numpy())
    assert np.array_equal(np.maximum(s["C"].to_numpy(), 100), h["haul_flatm"].to_numpy())
    assert (s["pull"] == 100).all() and np.allclose(s["trip"], trip(s["C"], s["L"]))
    # the reference land haul in the provided sea table (built at the pre-ADD-2 floor 100): same cost everywhere, route length within 13 m at all but
    # the 2 equal-cost path ties
    ref = pd.read_csv(ROOT / "data/inputs/sea_sets_v15b/headline/sites_haul_sea2kn.csv").set_index("UID").reindex(sites["UID"])
    assert np.array_equal(np.maximum(s["C"].to_numpy(), 100), np.maximum(ref["land_haul_flatm"].to_numpy(), 100))
    assert (np.abs(s["L"].to_numpy() - ref["land_haul_m"].to_numpy()) > 13).sum() <= 2


@pytest.mark.parametrize("mu,tab,pull", [(0.38, "mu0.38", 30 / 0.38), (0.1, "mu0.1", 300.0), (0.05, "mu0.05", 600.0),
                                         (0.5, "mu0.5", 60.0)])
def test_mu_rows_are_lcp_tables(tmp_path, sites, mu, tab, pull):
    """D056 (OP085 B1): the mu rows are the least-cost search on each raster (tests/test_engineb_audit_B1.py)."""
    s, _ = spec_for(tmp_path, sites, {"daybased.lit.mu": mu, "daybased.lit.haul": tab}, name=tab)
    assert np.allclose(s["pull"], pull)
    t = pd.read_csv(ROOT / f"data/processed/engineb/haul_{haul.TABLE_FILES[tab]}.csv").set_index("UID")
    t = t.reindex(sites["UID"])
    assert np.array_equal(s["C"].to_numpy(), t["C"].to_numpy(dtype=float)) and np.allclose(s["L"], t["L"])
    # on-outcrop sites (cost 0 on any raster) are the approved site_haul.csv on-outcrop sites
    h = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID").reindex(sites["UID"])
    on = h["flag"].astype(str).str.startswith("on_own_outcrop").to_numpy()
    assert np.array_equal(s["on_outcrop"].to_numpy(), on)
    assert (s["C"].to_numpy()[on] == 0).all()


def test_reprice_kernel_reproduces_c038():
    """The re-pricing used for mu 0.05 / 0.5 gives exactly the face table's C038 on the mu 0.38 raster."""
    from model_b.prep_haul import RASTERS, read_raster, reprice_rank0
    c, _ = read_raster(RASTERS[0.38])
    got = reprice_rank0(c)
    f0 = pd.read_parquet(ROOT / "data/processed/site_faces.parquet").query("face_rank == 0").set_index("UID")
    assert np.array_equal(got.to_numpy(), f0.loc[got.index, "C038"].to_numpy())


def test_buildstone_and_complexfar(tmp_path, sites):
    base, _ = spec_for(tmp_path, sites, {}, name="b0")
    bs, _ = spec_for(tmp_path, sites, {"daybased.lit.haul": "buildstone"}, name="b1")
    assert (np.maximum(bs["C"], MH) <= np.maximum(base["C"], MH) + 1e-9).all()   # a superset of classes
    bs01, _ = spec_for(tmp_path, sites, {"daybased.lit.haul": "buildstone_mu0.1", "daybased.lit.mu": 0.1}, name="b2")
    assert (bs01["pull"] == 300).all()
    mu01, _ = spec_for(tmp_path, sites, {"daybased.lit.haul": "mu0.1", "daybased.lit.mu": 0.1}, name="b2h")
    assert (bs01["C"] <= mu01["C"]).all()   # D056: own search at mu 0.1 over a superset of classes
    cf, _ = spec_for(tmp_path, sites, {"daybased.lit.haul": "complexfar"}, name="b3")
    far = sites["TWR_N"].to_numpy() >= 3
    t = pd.read_csv(ROOT / "data/processed/engineb/haul_complexfar.csv").set_index("UID").reindex(sites["UID"])
    d = np.hypot(t["src_x"].to_numpy() - sites["x"].to_numpy(), t["src_y"].to_numpy() - sites["y"].to_numpy())
    assert (d[far] >= 3000).all() and not cf["on_outcrop"].to_numpy()[far].any()
    assert np.array_equal(cf["C"].to_numpy()[~far], base["C"].to_numpy()[~far])
    assert (cf["C"].to_numpy()[far] >= base["C"].to_numpy()[far] - 1e-9).sum() >= 0.95 * far.sum()


def test_onsite(tmp_path, sites):
    s, _ = spec_for(tmp_path, sites, {"daybased.lit.onsite": True}, name="on")
    assert np.allclose(s["trip"], trip(0, 0))


def test_oxen_trip(tmp_path, sites):
    s, _ = spec_for(tmp_path, sites, {"daybased.lit.oxen": True}, name="ox")
    assert s["oxen"].all() and np.allclose(s["trip"], trip(s["C"], s["L"], 0.75, 0.75))


def test_realistic(tmp_path, sites):
    """19.6: the mu 0.38 table row; the long-route row when its length exceeds 1,000 m (D056 lcp tables)."""
    t38 = pd.read_csv(ROOT / "data/processed/engineb/haul_lcp_mu038.csv").set_index("UID").reindex(sites["UID"])
    t01 = pd.read_csv(ROOT / "data/processed/engineb/haul_lcp_mu01.csv").set_index("UID").reindex(sites["UID"])
    b = haul.base_rows().reindex(sites["UID"])
    long_ = t38["L"].to_numpy() > 1000
    s, _ = spec_for(tmp_path, sites, {"daybased.lit_rules": "realistic"}, name="r")
    assert np.array_equal(s["C"].to_numpy()[long_], t01["C"].to_numpy(dtype=float)[long_])
    assert np.array_equal(s["C"].to_numpy()[~long_], t38["C"].to_numpy(dtype=float)[~long_])
    assert np.allclose(s["L"].to_numpy()[long_], t01["L"].to_numpy()[long_])
    assert np.allclose(s["pull"].to_numpy()[long_], 300) and np.allclose(s["pull"].to_numpy()[~long_], 30 / 0.38)
    assert not s["oxen"].any() and (s["mf"] != 1).any()
    o, _ = spec_for(tmp_path, sites, {"daybased.lit_rules": "realistic_oxen"}, name="ro")
    assert np.array_equal(o["oxen"].to_numpy(), long_)
    assert np.array_equal(o["C"].to_numpy()[long_], b["C03"].to_numpy()[long_])
    assert np.allclose(o["L"].to_numpy()[long_], b["L"].to_numpy()[long_])


def test_sea_rows(tmp_path, sites):
    st = "data/inputs/sea_sets_v15b/headline/sites_haul_sea5kn.csv"
    s, _ = spec_for(tmp_path, sites, {"sea.sea_kn": 5}, name="sea", sea=ROOT / st, sea_tables=st)
    ref = pd.read_csv(ROOT / st).set_index("UID").reindex(sites["UID"])
    m = (ref["mode"] == "sea").to_numpy()
    assert s["sea"].to_numpy().sum() == m.sum() == 52
    assert np.allclose(s["trip"].to_numpy()[m], ref["sea_trip_h"].to_numpy()[m])
    assert (s["pull"].to_numpy()[m] == 100).all()


def test_headline_sea_and_phasing_not_inherited(tmp_path):
    p, _ = resolve(tmp_path, {})
    assert p["sea"]["sea_kn"] is None and p["time"]["phase_frac"] is None
    p, _ = resolve(tmp_path, {"time.phase_frac": 0.2, "sea.sea_kn": 2}, name="x",
                   sea_tables="data/inputs/sea_sets_v15b/headline/sites_haul_sea2kn.csv")
    assert p["sea"]["sea_kn"] == 2 and p["time"]["phase_frac"] == 0.2
