"""ADD-2 (supervisor, 2026-11-05 12:15; DECISION_LOG D057): min_haul_flatm 100 -> 15 (flat-m and m) in EVERY engine-B
run: the haul of a site on its outcrop and the floor of every whole route, in both the flat-m and the real-m term
(SCENARIOS.md 19.6 trip formula). Rows that set their own transport.min_haul_flatm keep their own value.

  1. on-outcrop sites: trip = 15/drag + 15/walk + load_unload, in both terms (base, lcp tables, onsite, oxen);
  2. the default comes from model_b/constants.yaml `addenda` (headline still says 100); a row override wins;
  3. no literal 100 floor remains anywhere in model_b/ (grep), and the engine-B tables hold no floored costs.
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from engineb_helpers import PARAMS, ROOT, resolve
from model_b import haul
from model_b.params import CONSTANTS

V, W, LU = 0.27, 1.39, 0.25  # headline drag_speed_ms, return_walk_ms, load_unload_h


@pytest.fixture(scope="module")
def sites():
    from model_b.run import load_sites
    return load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}})


def spec(tmp_path, sites, ov, name):
    p, _ = resolve(tmp_path, ov, family="daybased_literature", name=name)
    return haul.site_specs(p, sites)[0], p


def test_default_is_15_from_the_addendum_layer(tmp_path):
    head = yaml.safe_load(PARAMS.read_text())
    assert head["transport"]["min_haul_flatm"] == 100            # the headline file is not edited
    const = yaml.safe_load(CONSTANTS.read_text())
    assert const["addenda"]["ADD-2"] == {"transport.min_haul_flatm": 15}
    p, _ = resolve(tmp_path, {"daybased.p_coop": 1}, name="R056like")
    assert p["transport"]["min_haul_flatm"] == 15
    assert p["addenda"]["ADD-2"]["transport.min_haul_flatm"] == 15   # recorded in signature.json / run signature


def test_on_outcrop_trip_uses_15_in_both_terms(tmp_path, sites):
    s, p = spec(tmp_path, sites, {}, "base")
    on = s["on_outcrop"].to_numpy()
    assert on.sum() > 4900
    assert (s["C"].to_numpy()[on] == 0).all() and (s["L"].to_numpy()[on] == 0).all()
    want = 15 / V / 3600 + 15 / W / 3600 + LU
    assert np.allclose(s["trip"].to_numpy()[on], want)
    # both terms: a site with C < 15 <= L and one with L < 15 <= C get exactly one term floored
    C, L, t = s["C"].to_numpy(), s["L"].to_numpy(), s["trip"].to_numpy()
    assert np.allclose(t, np.maximum(C, 15) / V / 3600 + np.maximum(L, 15) / W / 3600 + LU)
    # sites with 15 < raw cost < 100 (site_haul.csv flag min_haul) now pay their own cost, not 100
    h = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID").reindex(sites["UID"])
    mid = ((h["flag"] == "min_haul") & (h["haul_raw_flatm"] > 15)).to_numpy()
    assert mid.sum() > 100
    assert np.array_equal(C[mid], h["haul_raw_flatm"].to_numpy()[mid])
    assert (t[mid] < 100 / V / 3600 + np.maximum(L[mid], 15) / W / 3600 + LU).all()


@pytest.mark.parametrize("ov,name", [({"daybased.lit.mu": 0.38, "daybased.lit.haul": "mu0.38"}, "m38"),
                                     ({"daybased.lit.haul": "complexfar"}, "cf"),
                                     ({"daybased.lit_rules": "realistic"}, "real")])
def test_table_rows_on_outcrop_use_15(tmp_path, sites, ov, name):
    s, _ = spec(tmp_path, sites, ov, name)
    z = ((s["C"] == 0) & (s["L"] == 0) & ~s["oxen"]).to_numpy()
    assert z.sum() > 4000
    assert np.allclose(s["trip"].to_numpy()[z], 15 / V / 3600 + 15 / W / 3600 + LU)


def test_onsite_and_oxen_use_15(tmp_path, sites):
    s, _ = spec(tmp_path, sites, {"daybased.lit.onsite": True}, "on")
    assert np.allclose(s["trip"], 15 / V / 3600 + 15 / W / 3600 + LU)
    o, _ = spec(tmp_path, sites, {"daybased.lit.onsite": True, "daybased.lit.oxen": True}, "onox")
    assert np.allclose(o["trip"], 30 / 0.75 / 3600 + LU)


@pytest.mark.parametrize("mh", [100, 200, 0])
def test_row_override_wins(tmp_path, sites, mh):
    """A row with its own transport.min_haul_flatm (e.g. R272 = 200) keeps it over the addendum."""
    s, p = spec(tmp_path, sites, {"transport.min_haul_flatm": mh}, f"own{mh}")
    assert p["transport"]["min_haul_flatm"] == mh
    C, L = s["C"].to_numpy(), s["L"].to_numpy()
    assert np.allclose(s["trip"], np.maximum(C, mh) / V / 3600 + np.maximum(L, mh) / W / 3600 + LU)
    on = s["on_outcrop"].to_numpy()
    assert np.allclose(s["trip"].to_numpy()[on], mh / V / 3600 + mh / W / 3600 + LU)


def test_override_100_reproduces_the_pre_add2_trip(tmp_path, sites):
    """With the row value 100, the base trip equals the old one built on site_haul.csv's floored haul_flatm."""
    s, _ = spec(tmp_path, sites, {"transport.min_haul_flatm": 100}, "old")
    h = pd.read_csv(ROOT / "data/processed/site_haul.csv").set_index("UID").reindex(sites["UID"])
    old = h["haul_flatm"].to_numpy() / V / 3600 + np.maximum(s["L"].to_numpy(), 100) / W / 3600 + LU
    assert np.allclose(s["trip"], old)


def test_negative_min_haul_rejected(tmp_path):
    with pytest.raises(ValueError):
        resolve(tmp_path, {"transport.min_haul_flatm": -1}, name="neg")


# --------------------------------------------------------------------------- no literal floor in model_b/
FLOOR_PATTERNS = [
    re.compile(r"\bmax(imum)?\s*\([^()\n]*\b100(\.0*)?\s*\)"),   # max(x, 100) / np.maximum(x, 100.0)
    re.compile(r"\bmax(imum)?\s*\(\s*100(\.0*)?\s*,"),           # max(100, x)
    re.compile(r"\bclip\s*\([^()\n]*\blower\s*=\s*100\b"),
    re.compile(r"fillna\s*\(\s*100(\.0*)?\s*\)"),                # a missing haul set to the floor
    re.compile(r"min_haul\w*\s*[:=]\s*100\b"),                   # a hard-coded parameter value
    re.compile(r"\bhaul_flatm\"\]"),                               # site_haul.csv's floored column, read as cost
]


def test_no_literal_100_floor_in_model_b():
    hits = []
    for f in sorted((ROOT / "model_b").rglob("*")):
        if f.suffix not in (".py", ".yaml") or "__pycache__" in f.parts:
            continue
        for i, line in enumerate(f.read_text().splitlines(), 1):
            code = line.split("#", 1)[0] if f.suffix == ".py" else line
            if any(pt.search(code) for pt in FLOOR_PATTERNS):
                hits.append(f"{f.relative_to(ROOT)}:{i}: {line.strip()}")
    assert not hits, "literal minimum-haul floor in model_b/:\n" + "\n".join(hits)
    # the trip floor is read from the resolved parameter
    src = (ROOT / "model_b/haul.py").read_text()
    assert 'mh = float(tr["min_haul_flatm"])' in src
    # ADD-4 L1: + 1 in haul.transport_mh_estimate (the rails/dry cost, flag add4.rails_cost_choice)
    assert src.count("np.maximum(C, mh)") == 3 and src.count("np.maximum(L, mh)") == 3


def test_the_patterns_catch_a_literal_floor():
    for bad in ['np.maximum(C, 100)', 'max(L,100.0)', 'np.maximum(100, x)', 'h["x"].fillna(100)',
                'min_haul_flatm: 100', 'C = h["haul_flatm"].astype(float)']:
        assert any(pt.search(bad) for pt in FLOOR_PATTERNS), bad


def test_engineb_tables_hold_no_floored_costs():
    """ADD-2 rebuild: no engine-B table stores the 100 floor (complexfar's base rows were floored before D057)."""
    for f in sorted((ROOT / "data/processed/engineb").glob("haul_*.csv")):
        t = pd.read_csv(f)
        assert (t["C"] == 0).sum() >= 4600, f.name           # on-outcrop sites keep cost 0 (floored in the trip)
        assert ((t["C"] > 0) & (t["C"] < 100)).sum() > 100, f.name
        assert (t["C"] == 100).sum() < 10, f.name            # no pile-up at the old floor (complexfar had 5,012)
    cf = pd.read_csv(ROOT / "data/processed/engineb/haul_complexfar.csv").set_index("UID")
    b = haul.base_rows().reindex(cf.index)
    near = cf["settled"] == 0
    assert np.array_equal(cf.loc[near, "C"].to_numpy(dtype=float), b.loc[near, "C03"].to_numpy())
