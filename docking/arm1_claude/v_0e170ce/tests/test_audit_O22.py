"""OP085 O22 (SCENARIOS.md 4.1: 'First-tower prior for the face' only): the other dimensions start at Q = 0."""
import numpy as np
from audit_helpers import model


def test_non_face_dimensions_start_at_zero(fixture_cfg):
    m = model(fixture_cfg)
    a = next(iter(m.agents.values()))
    a.activate(0)
    for k in a.dims[1:]:
        assert np.all(a.qd[k] == 0.0)
    assert np.all(a.qd["face"] < 0)
