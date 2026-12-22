"""D066 (the lead, 5 Nov, scope of addendum 4): L2 (bedrock_everywhere) and L3 (load_per_tonne) apply to the
season-based engine only. In engine B both flags are inert: every row keeps its own quarry rule and its own
load_unload_h exactly as before addendum 4, whatever the defaults or the row's add4 keys say."""
import numpy as np

from engineb_helpers import resolve, synthetic_sites, synthetic_spec
from model_b.params import add4_on, load_ph_per_t
from model_b.sim import IslandB


def test_defaults_and_row_keys_resolve_off(tmp_path):
    for i, ov in enumerate(({}, {"add4.bedrock_everywhere": True, "add4.load_per_tonne": True})):
        p, _ = resolve(tmp_path, ov, name=f"r{i}")
        assert not add4_on(p, "bedrock_everywhere") and not add4_on(p, "load_per_tonne")
        assert p["transport"]["load_unload_h"] == 0.25  # the headline per-crew loading, unchanged
        assert load_ph_per_t(p) == 0.0


def test_row_own_loading_kept(tmp_path):
    p, _ = resolve(tmp_path, {"add4.load_per_tonne": True, "transport.load_unload_h": 0.5}, name="own")
    assert p["transport"]["load_unload_h"] == 0.5 and load_ph_per_t(p) == 0.0


def test_island_identical_with_and_without_row_flags(tmp_path):
    out = []
    for i, ov in enumerate(({}, {"add4.bedrock_everywhere": True, "add4.load_per_tonne": True})):
        q, _ = resolve(tmp_path, {"daybased.p_coop": 1, **ov}, name=f"i{i}")
        r = IslandB(q, synthetic_spec(2, trip=0.3, pool_q=200.0), synthetic_sites(2), 11).run().runs
        out.append([(x.mh_tr, x.t_fin) for x in r])
    assert out[0] == out[1]
    assert np.isfinite(np.array(out[0], dtype=float)).all()
