"""OP085 run-time fix (supervisor): the trimmed block array is a copy (the oversized batch buffer is freed) and each
tower's blocks are a slice (a view) of it, not a copy, so whole-island P100 rows fit 8 processes."""
import numpy as np
from audit_helpers import model, params

from model import mechanisms as mech


def test_trimmed_copy_and_tower_views(fixture_cfg):
    p = params()
    m, tw = mech.draw_blocks(np.random.default_rng(1), p, 3, 1.0)
    assert m.base is None  # owns its data (not a view of the batch buffer)
    mm = model(fixture_cfg)
    a = next(x for x in mm.agents.values() if x.towers >= 2)
    v = a.tower_masses(1)
    assert np.shares_memory(v, a.block_masses) and v.base is not None
    assert np.array_equal(v, a.block_masses[a.block_tower == 1])
