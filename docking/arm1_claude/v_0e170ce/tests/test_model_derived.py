"""Every derived value listed at the end of PARAMETERS.md is reproduced by the code (rel. tol 1e-6)."""
import pytest

from model import derived


def test_all_derived_values(pd_):
    p, d = pd_
    listed = p["derived"]
    assert len(listed) == 14
    for k, v in listed.items():
        assert d[k] == pytest.approx(v, rel=1e-6), k


def test_n_phases(pd_):
    p, d = pd_
    assert d["n_phases"] == p["time"]["n_phases"]


def test_course_shares_sum_to_one(pd_):
    p, _ = pd_
    w = derived.course_mass_shares(p["stages"]["geometry"])
    assert len(w) == 16 and w.sum() == pytest.approx(1.0) and (w[:-1] > w[1:]).all()


def test_facade_uses_actual_difference(pd_):
    """The YAML comment says 90.65 ph/m3; 131.2 - 40.95 = 90.25, which is what reproduces 18975.19."""
    p, d = pd_
    f = p["stages"]["facade"]
    diff = f["facade_ph_m3_mid"] - f["cyclopean_ph_m3_mid"]
    assert diff == pytest.approx(90.25)
    assert d["facade_extra_ph_per_tower"] == pytest.approx(
        derived.outer_cone_face_m2(p["stages"]["geometry"]) * p["stages"]["facing_thickness_m"] * diff)
