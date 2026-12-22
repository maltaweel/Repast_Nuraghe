"""ADD-4 S3: the population ceiling is checked against all residents of the communities that exist at that time
(started or waiting; in engine A every site of the run exists from season 0), not the active cohort only; a row that
exceeds it reports ceiling_binding: true and applies the redraw rule as written (k = 1..100, then scale)."""
import json

from audit_helpers import model

from model import mechanisms as mech
from model import outputs


def test_ceiling_on_all_communities(fixture_cfg, tmp_path):
    free = model(fixture_cfg, seed=2, overrides={"work_party.population_ceiling": None})
    tot = float(free.residents.sum())
    top = max(float(free.residents[mem].sum()) for mem in free.cohort_members)
    cap = (tot + top) / 2.0  # above every cohort, below the island
    m = model(fixture_cfg, seed=2, overrides={"work_party.population_ceiling": cap})
    assert m.ceiling_binding and float(m.residents.sum()) <= cap + 1e-6  # old rule: no cohort exceeds it, no redraw
    # the redraw rule as written, on all sites in canonical order
    towers = [int(t) for t in m.sites["TWR_N"]]
    want, k, scaled = mech.apply_population_ceiling(m.p, 2, towers, list(free.residents))
    assert list(m.residents) == want and m.ceiling_info == [("all", k, scaled)] and k >= 1
    m.run()
    outputs.write_seed(tmp_path, 2, "sig", m, m.gather_results(), m.n, {"scenario": "t"})
    isl = json.loads((tmp_path / "seed_002/island.json").read_text())
    assert isl["ceiling_binding"] is True and isl["population_ceiling_redraws"]


def test_not_binding(fixture_cfg):
    m = model(fixture_cfg, seed=2)
    assert not m.ceiling_binding and m.ceiling_info == [("all", 0, False)]
