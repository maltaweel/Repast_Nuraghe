"""OP085 O28 (SCENARIOS.md 15.2: 'the lower (1 - vault_share) part runs normally; ... then the vault part runs (help may
be asked; no skill credit)'): the build skill credit comes with the lower part; the vault part gives none."""
from test_wave3_helpers import w3_model

from model import wave3 as mw3

MASONS = {"pool0": 2, "per_new": 3, "vault_share": 0.5, "need": "tholos",
          "exempt_types": ["Nuraghe a corridoio (protonuraghe)"]}


def test_credit_on_the_lower_part(fixture_cfg):
    m, p, d, _ = w3_model(fixture_cfg, {"switch.masons": MASONS}, seed=1)
    a = next(x for x in m.agents.values() if x.w3.mason_need)
    a.activate(0)
    tasks, _t = mw3.build_tasks(a, 0, 0, 0, False)
    lower, vault = [t for t in tasks if t.stage == "build"]
    assert lower.mason_lower and lower.skill_credit and lower.helper_credit
    assert vault.gate == "mason" and not vault.skill_credit and not vault.helper_credit
