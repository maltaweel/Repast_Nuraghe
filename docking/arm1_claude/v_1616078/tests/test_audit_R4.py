"""OP085 R4: resume() with an addition crew keeps the drawn party in the reported `builders` (and builders_total);
the addition crew is reported separately (builders_final / builders_additions)."""
from audit_helpers import model


def test_builders_reported_unchanged(fixture_cfg):
    m = model(fixture_cfg)
    a = next(iter(m.agents.values()))
    b0 = a.builders
    a.resume(0, a.towers, max(1, b0 // 2))
    rows = {r["idx"]: r for r in m.gather_results()[0]}
    assert a.builders == max(1, b0 // 2) and rows[a.idx]["builders"] == b0
