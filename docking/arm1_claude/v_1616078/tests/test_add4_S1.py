"""ADD-4 S1: relays actually made (a hand-off executed: a helper hauled leg 1) are reported as relay_share_made, relays
chosen as relay_share_chosen (both shares of the towers started). Engine A had no relay_share_towers field; the
per-site count n_relay_towers (chosen) is kept, n_relay_made / n_towers_started are added."""
import json

from audit_helpers import model

from model import outputs


def test_relay_shares(fixture_cfg, tmp_path):
    # explore every dimension, everybody accepts: relays are chosen, and some are made
    m = model(fixture_cfg, overrides={"cooperation.epsilon": 1.0, "cooperation.accept_fixed": 1.0})
    m.run()
    res = m.gather_results()
    outputs.write_seed(tmp_path, 1, "sig", m, res, m.n, {"scenario": "t"})
    isl = json.loads((tmp_path / "seed_001/island.json").read_text())
    rows = res[0]
    started = sum(r["n_towers_started"] for r in rows)
    chosen = sum(r["n_relay_towers"] for r in rows)
    made = sum(r["n_relay_made"] for r in rows)
    assert started == sum(len(a.face_log) for a in m.agents.values()) and started >= sum(r["TWR_N"] for r in rows)
    assert 0 < made <= chosen
    assert isl["relay_share_chosen"] == chosen / started and isl["relay_share_made"] == made / started
    # made = the towers whose transport (relay leg 1) received helper work
    for a in m.agents.values():
        assert a.relay_made <= {t for (t, _m, _f, _r, ri) in a.face_log if ri > 0}
    assert "relay_share_towers" not in isl
