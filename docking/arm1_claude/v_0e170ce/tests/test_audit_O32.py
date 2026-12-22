"""OP085 O32 (SCENARIOS.md 16.1 profiles are rules of land routes, 'short is the dry-ground rule'; the sea face has its
own crews, PARAMETERS.md 141): a short-profile pull does not split or crew a sea face."""
import numpy as np
from test_wave3_helpers import w3_model

from model import wave3 as mw3


def test_sea_face_ignores_the_short_pull(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.haul_profile": {"short": {"pull_kg": 21.0}}})
    a = next(iter(m.agents.values()))
    sea = {"mode": "sea"}
    assert mw3.split_pull(a, sea) == d["pull_kg_per_person_short"]
    land = next(f for f in a.faces if f["mode"] == "land")
    if not land["rails"]:
        assert mw3.split_pull(a, land) == 21.0
    assert np.isfinite(mw3.split_pull(a, sea))
