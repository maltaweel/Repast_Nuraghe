"""OP085 O6 (SCENARIOS.md 4.1 'The face is copied by matching outcrop region'): headline imitation copies the
neighbour's face REGION, not its rank."""
from audit_helpers import model

from model import mechanisms as mech
from model.community import DONE


def test_imitation_copies_the_region(fixture_cfg):
    m = model(fixture_cfg, overrides={"cooperation.p_imit": 1.0, "cooperation.epsilon": 0.0})
    a = next(x for x in m.agents.values() if len(x.faces) >= 3 and x.neighbours and not x.near)
    a.activate(0)
    tgt = a.faces[2]
    j = a.neighbours[0][0]
    # the neighbour used a face of the same region at ITS rank 0
    snap = {j: (DONE, 10, 0, 0, 0, 0.0, 0.5, ("land", mech.face_key(tgt), (1, 1, 1), 0, 0), (), False)}
    a.last_cost_t = 1.0
    a.start_tower(snap)
    assert a.strategy[0] == 2 and a.n_imitations == 1
