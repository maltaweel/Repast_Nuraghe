"""OP085 B6 (D056): model_b/RUNLIST_INTEGRATION.md describes scripts/runlist.py as it is: the engine-B dispatch
(analyse_b, the --engine b command, island_b.json counting, model_b.summarise) is in runlist.py (D049/D050), so the
document must not say runlist.py was not edited, and every runlist function it names must exist."""
import re

from engineb_helpers import ROOT

DOC = ROOT / "model_b/RUNLIST_INTEGRATION.md"
RL = (ROOT / "scripts/runlist.py").read_text()


def test_doc_does_not_claim_runlist_unedited():
    txt = DOC.read_text()
    assert not re.search(r"runlist\.py`?\s+(was|is)\s+not\s+edited", txt, re.I)
    assert "analyse_b" in txt


def test_named_runlist_hooks_exist():
    txt = DOC.read_text()
    for fn in set(re.findall(r"`(analyse_b|analyse|auto_procs|run_cell|write_scenario|scenario_dict)\(\)`", txt)):
        assert re.search(rf"^def {fn}\(", RL, re.M), fn
    for marker in ('cmd[2:2] = ["--engine", "b"]', "seed_*/island_b.json", '"model_b.summarise"', "def analyse_b("):
        assert marker in RL, marker
