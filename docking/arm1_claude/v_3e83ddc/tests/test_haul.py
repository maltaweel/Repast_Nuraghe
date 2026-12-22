"""Edge-cost convention checks for scripts/compute_haul.py on tiny synthetic grids."""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compute_haul import DC, DR, STEP_LEN, backtrack, dijkstra_multi  # noqa: E402

N, NE, E, SE, S, SW, W, NW = range(1, 9)


def grid(h, w, val):
    return np.full((8, h, w), val, dtype=np.uint8)


def src(h, w, *cells):
    m = np.zeros((h, w), dtype=bool)
    for r, c in cells:
        m[r, c] = True
    return m


def test_direction_offsets():
    # band order N, NE, E, SE, S, SW, W, NW; row index grows southwards
    assert (DR[N], DC[N]) == (-1, 0) and (DR[E], DC[E]) == (0, 1)
    assert (DR[SE], DC[SE]) == (1, 1) and (DR[NW], DC[NW]) == (-1, -1)


def test_cost_taken_at_from_cell_in_haul_direction():
    # 1x3 ramp: moving east costs 50 (uphill), moving west costs 20 (downhill)
    c = np.zeros((8, 1, 3), np.uint8)
    c[E - 1] = 50
    c[W - 1] = 20
    d, p = dijkstra_multi(c, src(1, 3, (0, 0)), DR, DC)
    assert list(d) == [0, 50, 100]          # outcrop at west end, haul eastwards = uphill
    d, p = dijkstra_multi(c, src(1, 3, (0, 2)), DR, DC)
    assert list(d) == [40, 20, 0]           # outcrop at east end, haul westwards = downhill


def test_band_value_read_at_origin_not_destination():
    c = np.zeros((8, 1, 2), np.uint8)
    c[E - 1, 0, 0] = 7     # leaving cell 0 eastwards
    c[E - 1, 0, 1] = 99    # leaving cell 1 eastwards (off-grid; must not be used)
    d, _ = dijkstra_multi(c, src(1, 2, (0, 0)), DR, DC)
    assert d[1] == 7


def test_zero_is_impassable_and_unreachable_is_minus_one():
    c = grid(1, 3, 10)
    c[:, 0, 1] = 0         # middle cell: no moves out of it
    c[E - 1, 0, 0] = 0     # cannot go east from cell 0
    d, p = dijkstra_multi(c, src(1, 3, (0, 0)), DR, DC)
    assert d[1] == -1 and d[2] == -1 and p[2] == 0


def test_diagonal_band_used_as_is_and_backtrack():
    c = grid(3, 3, 30)
    for k in (NE, SE, SW, NW):
        c[k - 1] = 42      # diagonal values already include sqrt(2)
    d, p = dijkstra_multi(c, src(3, 3, (0, 0)), DR, DC)
    assert d.reshape(3, 3)[2, 2] == 84      # two diagonal steps, no extra sqrt(2)
    s, length, n = backtrack(p, 3, 8, DR, DC, STEP_LEN)
    assert s == 0 and n == 3 and math.isclose(length, 2 * math.sqrt(2))


def test_multi_source_picks_cheapest_and_asymmetry():
    # 1x5; going east costs 10, going west costs 30. Sources at both ends.
    c = np.zeros((8, 1, 5), np.uint8)
    c[E - 1] = 10
    c[W - 1] = 30
    d, p = dijkstra_multi(c, src(1, 5, (0, 0), (0, 4)), DR, DC)
    assert list(d) == [0, 10, 20, 30, 0]   # from west: 30 at cell 3 ties with east's 30
    s, _, _ = backtrack(p, 5, 3, DR, DC, STEP_LEN)
    assert s in (0, 4)
    d2, p2 = dijkstra_multi(c, src(1, 5, (0, 0), (0, 4)), DR, DC)
    assert np.array_equal(p, p2)            # deterministic
