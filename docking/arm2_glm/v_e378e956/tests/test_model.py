"""Model unit tests: blocks, work parties, stage hours per the canonical spec."""
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from model import params as P
from model import blocks as B


@pytest.fixture(scope="module")
def p():
    return P.load()


def test_params_derived_checks(p):
    # load() asserts the file's own derived block internally; reaching here means pass
    assert p["time"]["n_phases"] == 10
    assert p["seeds"]["seeds"] == [1, 100]


def test_seeds_range(p):
    assert P.seeds(p) == list(range(1, 101))


def test_residents_rows(p):
    rng = np.random.default_rng([1, 9067800])
    r = B.residents_draw(p, rng, 1)
    assert 5 <= r <= 40
    r7 = B.residents_draw(p, np.random.default_rng([1, 9067800]), 7)
    assert 330 <= r7 <= 400


def test_builders_formula(p):
    assert B.builders(p, 40) == max(1, int(np.floor(0.4 * 40 + 0.5)))
    assert B.builders(p, 5) >= 1


def test_blocks_about_2500_per_tower(p):
    # lognormal(median 450, sigma 0.6) has mean 450*exp(0.18)=538 kg, so a 1,350 t tower
    # fills in ~2,510 blocks (the crossing block included), not Webster's nominal 3,000.
    rng = np.random.default_rng([1, 168700])
    masses, tower_of = B.draw_blocks(p, rng, 1, 1.0)
    expected_n = p["stone"]["tonnes_per_tower"] * 1000 / (p["stone"]["block_median_kg"] * np.exp(p["stone"]["block_sigma"] ** 2 / 2))
    assert len(masses) == pytest.approx(expected_n, rel=0.12)
    assert masses.sum() >= p["stone"]["tonnes_per_tower"] * 1000 * 1.0
    # mass factor: volume is fixed; the same draw sequence scales by mf, block
    # count unchanged, total mass scales (parameters_headline.yaml block_draw_rule)
    rng2 = np.random.default_rng([1, 168700])
    masses_b, _ = B.draw_blocks(p, rng2, 1, 3000 / 2386)
    assert len(masses_b) == len(masses)
    assert masses_b.sum() == pytest.approx(masses.sum() * 3000 / 2386, rel=1e-6)


def test_stage_hours_anchors(p):
    # single monotorre, off outcrop, scree quarrying: total MH in the Webster ballpark
    st = B.stage_hours(p, 1, 1.0, on_outcrop=False, is_protonuraghe=False,
                       builders_n=16, masses=np.full(3000, 450.0))
    webster_total_md = (p["stages"]["webster_md_per_tower_quarry"]
                        + p["stages"]["webster_md_per_tower_dress"]
                        + p["stages"]["webster_md_per_tower_build"])
    # 1-tower: no dressing; transport is added separately; quarry via scree rate
    assert st["dress"] == 0
    assert st["build"] == pytest.approx(p["derived"]["build_ph_per_tower"])
    assert st["quarry"] == pytest.approx(p["derived"]["quarry_ph_per_tower_scree"])
    assert st["lift"] == pytest.approx(3000 * p["derived"]["lift_ph_per_piece_stair"])


def test_learning_discount(p):
    st1 = B.stage_hours(p, 1, 1.0, False, False, 16, np.full(100, 450.0))
    st3 = B.stage_hours(p, 3, 1.0, False, False, 16, np.full(300, 450.0))
    r = p["stages"]["learning_rate"]
    assert st3["build"] == pytest.approx(st1["build"] * (1 + (1 - r) + (1 - r) ** 2))


def test_transport_hours(p):
    tr = p["transport"]
    masses = np.array([450.0])
    crew = np.ceil(masses / (tr["f_person_kgf"] / tr["mu_short"]))
    trip = (max(1000.0, 100) / tr["drag_speed_ms"] / 3600 + max(1000.0, 100) / tr["return_walk_ms"] / 3600
            + tr["load_unload_h"])
    assert B.transport_hours(p, masses, 1000.0, 1000.0, False) == pytest.approx(crew[0] * trip)


def test_mass_factor_and_hardness(p):
    assert P.mass_factor(p, "basalt") == pytest.approx(3000 / 2386)
    assert P.hardness(p, "granite") == 2.0
    assert P.hardness(p, "unknown class") == 1.0
