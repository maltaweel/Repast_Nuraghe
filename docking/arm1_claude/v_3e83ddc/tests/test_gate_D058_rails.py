"""D058 (the lead's gate item 3, 5 Nov 2026): the per-site rails rule is decided by the site's dry-ground (mu 0.38)
route length, not by face 0's length on the mu 0.3 surface."""
import pandas as pd
import pytest
import yaml
from pathlib import Path

from model import inputs

ROOT = Path(__file__).resolve().parents[1]
ADD2 = ROOT / "data/processed/add2"


def _p():
    p = yaml.safe_load(open(ROOT / "data/inputs/params/parameters_headline.yaml"))
    p["transport"]["min_haul_flatm"] = 15
    return p


def _paths(faces=ADD2 / "site_faces.parquet"):
    paths = inputs.model_paths(inputs.load_config(ROOT / "config.yaml"))
    paths["site_faces"] = faces
    return paths


def test_headline_rails_table_is_the_gated_mu038_route():
    r = pd.read_csv(ADD2 / "site_rails_mu038.csv").set_index("UID")
    t = pd.read_csv(ADD2 / "engineb/haul_lcp_mu038.csv").set_index("UID").loc[r.index]
    assert len(r) == 7167
    assert (r["L038_m"] - t["L"]).abs().max() < 1e-6
    assert (r["C038_route"] == t["C"]).all() and (r["cls038"] == t["cls"]).all()


@pytest.mark.parametrize("faces", [ADD2 / "site_faces.parquet", ADD2 / "stones7/site_faces.parquet"])
def test_site_rails_follow_the_mu038_route(faces):
    p = _p()
    thr = p["transport"]["long_min_haul_m"]
    r = pd.read_csv(faces.parent / "site_rails_mu038.csv").set_index("UID")
    f = pd.read_parquet(faces, columns=["UID", "face_rank", "mode", "L_m"])
    f0 = f[(f["face_rank"] == 0) & (f["mode"] == "land")].set_index("UID")["L_m"]
    flip = sorted(u for u in r.index if (r.at[u, "L038_m"] > thr) != (f0[u] > thr))
    assert flip, "the case the rule decides must exist"
    paths = _paths(faces)
    paths["no_sea"] = True
    uids = flip + list(r.index[:20])
    out, _ = inputs.load_faces(p, paths, uids)
    for u in uids:
        rails = r.at[u, "L038_m"] > thr
        for fc in (x for x in out[u] if x["mode"] == "land"):
            assert fc["rails"] == rails, u
            assert fc["mu"] == (p["transport"]["mu_long"] if rails else p["transport"]["mu_short"])
            assert fc["C"] == (fc["C01"] if rails else fc["C038"]), u


def test_missing_rails_table_fails_loudly(tmp_path):
    fp = tmp_path / "site_faces.parquet"
    pd.read_parquet(ADD2 / "site_faces.parquet").head(10).to_parquet(fp)
    paths = _paths(fp)
    paths["no_sea"] = True
    uids = list(pd.read_parquet(fp)["UID"].unique())
    with pytest.raises(FileNotFoundError, match="site_rails_mu038"):
        inputs.load_faces(_p(), paths, uids)


def test_near_site_uses_the_mu038_route():
    """Spec addendum 3: the near-site rule (ADD-1) uses the site's dry-ground route length (site_L038), not face 0's
    length on the mu 0.3 surface. The 7 headline sites whose mu 0.3 face-0 route is > 1,000 m but whose mu 0.38
    route is <= 1,000 m are near sites."""
    from model import mechanisms as mech
    p = _p()
    thr = p["addendum"]["near_site_fixed_face_m"] if "addendum" in p else 1000
    p.setdefault("addendum", {})["near_site_fixed_face_m"] = thr
    r = pd.read_csv(ADD2 / "site_rails_mu038.csv").set_index("UID")
    f = pd.read_parquet(ADD2 / "site_faces.parquet", columns=["UID", "face_rank", "mode", "L_m"])
    f0 = f[(f["face_rank"] == 0) & (f["mode"] == "land")].set_index("UID")["L_m"]
    flip = [u for u in r.index if (r.at[u, "L038_m"] <= thr) != (f0[u] <= thr)]
    assert len(flip) == 7
    for u in flip:
        face = {"mode": "land", "L": float(f0[u])}
        assert mech.near_site(p, [face]) == (float(f0[u]) <= thr)  # no table loaded: face 0's L (smoke only)
        face["site_L038"] = float(r.at[u, "L038_m"])
        assert mech.near_site(p, [face]) == (r.at[u, "L038_m"] <= thr)
