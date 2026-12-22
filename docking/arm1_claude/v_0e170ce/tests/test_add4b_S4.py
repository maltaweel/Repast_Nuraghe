"""ADD-4 S4, engine B: every literal 100 m minimum of the spec reads transport.min_haul_flatm (15). Engine B lines:
SC:855 (trip, both terms), SC:872 (onsite), the unreachable-site local quarry (parameters_headline.yaml:44 unreachable_policy), and the
new ADD-4 L1 cost of the realistic rails/dry choice. SC:125, 565, 602, 614 and PM:141 are engine-A rules (whole
route of section 6, 14.7 fill carry, 14.11 bichrome, 14.12 carts, sea-face crews) that engine B does not have."""
import numpy as np
import pytest

from engineb_helpers import resolve
from model_b import haul


@pytest.fixture(scope="module")
def sites():
    from model_b.run import load_sites
    return load_sites({"inputs": {"sites_gpkg": "data/nurnet_nuraghi_7167_v2.gpkg"}}).head(40)


@pytest.mark.parametrize("mh", [15, 7])
def test_every_engine_b_floor_reads_the_parameter(tmp_path, sites, mh):
    ov = {} if mh == 15 else {"transport.min_haul_flatm": mh}
    p, _ = resolve(tmp_path, ov, name=f"m{mh}")
    s = haul.site_specs(p, sites)[0]
    on = s["on_outcrop"].to_numpy()
    assert on.any() and np.allclose(s["trip"].to_numpy()[on], mh / 0.27 / 3600 + mh / 1.39 / 3600 + 0.25)
    p2, _ = resolve(tmp_path, {**ov, "daybased.lit.onsite": True}, name=f"o{mh}")
    assert np.allclose(haul.site_specs(p2, sites)[0]["trip"], mh / 0.27 / 3600 + mh / 1.39 / 3600 + 0.25)


@pytest.mark.parametrize("mh", [15, 7])
def test_rails_cost_uses_the_floor(tmp_path, mh):
    """L1 cost estimate on a zero-length route: trip and laying length both floored at min_haul_flatm."""
    import pandas as pd
    p, _ = resolve(tmp_path, {"transport.min_haul_flatm": mh}, name=f"c{mh}")
    zero = np.zeros(1)
    a = haul.transport_mh_estimate(p, np.array([1350.0]), zero, zero, np.array(["granite"]), 300.0)
    b = haul.transport_mh_estimate(p, np.array([1350.0]), zero + mh, zero + mh, np.array(["granite"]), 300.0)
    assert a == pytest.approx(b)
    t = pd.DataFrame({"C": [0.0], "L": [0.0], "cls": ["granite"]})
    sites = pd.DataFrame({"TWR_N": [1]})
    _, _, _, lay = haul.rails_by_cost(p, sites, t, t)
    assert lay[0] == pytest.approx(2.0 * mh)
