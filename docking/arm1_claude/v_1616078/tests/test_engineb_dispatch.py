"""Engine B 19.4 dispatch and pool work (the site kernel), on hand-checked cases."""
import numpy as np

from model_b.site import simulate

E_I = np.zeros(0, dtype=np.int64)
E_F = np.zeros(0, dtype=np.float64)


def run(crew, mass, trip, hh, n_coop, pool, joins=(), t_max=1e9, log=False):
    crew = np.asarray(crew, dtype=np.int64)
    mass = np.asarray(mass, dtype=np.float64)
    n = len(crew)
    lj, lt, lw = (np.zeros(n, np.int64), np.zeros(n), np.zeros(n, np.int64)) if log else (E_I, E_F, E_I)
    jt = np.array([j[0] for j in joins], dtype=np.float64)
    jn = np.array([j[1] for j in joins], dtype=np.int64)
    t, mh, fin, _, _ = simulate(crew, mass, float(trip), np.asarray(hh, dtype=np.int64), int(n_coop), float(pool),
                                0.0, jt, jn, float(t_max), lj, lt, lw)
    return (t, mh, fin, list(lj), list(lt), list(lw)) if log else (t, mh, fin)


def test_two_cooperators_three_blocks():
    t, mh, fin = run([1, 1, 1], [1, 1, 1], 1.0, [], 2, 0.0)
    assert fin and t == 2.0 and mh == 3.0


def test_earliest_in_draw_order_among_fitting():
    # 3 cooperators: block 0 (crew 2) then block 1 (crew 1) start at 0; block 2 (crew 3) waits for t = 1
    t, mh, fin, order, ts, who = run([2, 1, 3], [1, 1, 1], 1.0, [], 3, 0.0, log=True)
    assert order == [0, 1, 2] and ts == [0.0, 0.0, 1.0] and t == 2.0
    # after block 0 (crew 2) one cooperator is free: block 1 (crew 3) does not fit, block 2 (crew 1) goes now
    t, mh, fin, order, ts, who = run([2, 3, 1], [1, 1, 1], 1.0, [], 3, 0.0, log=True)
    assert order == [0, 2, 1] and ts == [0.0, 0.0, 1.0] and t == 2.0


def test_household_first_and_drags_with_all_members():
    # 3 cooperators and one household of 3: a crew-2 block goes to the household (whole household, 3 MH/h)
    t, mh, fin, order, ts, who = run([2], [1], 2.0, [3], 3, 0.0, log=True)
    assert who == [0] and mh == 6.0
    # first household (index order) with at least the crew: hh 1 (size 4) for a crew-3 block
    t, mh, fin, order, ts, who = run([3], [1], 1.0, [2, 4], 0, 0.0, log=True)
    assert who == [1] and mh == 4.0
    # otherwise the first c free cooperators
    t, mh, fin, order, ts, who = run([3], [1], 1.0, [2], 3, 0.0, log=True)
    assert who == [-1] and mh == 3.0


def test_pool_by_free_workers_and_interpolated_finish():
    # hh [1] and 1 cooperator both haul until t = 10; then the pool (4 MH) with 2 workers: finish 12
    t, mh, fin = run([1, 1], [1, 1], 10.0, [1], 1, 4.0)
    assert fin and abs(t - 12.0) < 1e-12 and mh == 20.0


def test_pool_capped_by_delivery():
    # 2 cooperators; blocks 1, 1, 2 kg; pool 8 MH. At t = 10, 2 of 4 kg delivered: cap 4 MH. One worker is free
    # over [10, 20] (10 MH possible) but only 4 MH may be done; after the last delivery 4 MH / 2 workers = 2 h.
    t, mh, fin = run([1, 1, 1], [1, 1, 2], 10.0, [], 2, 8.0)
    assert abs(t - 22.0) < 1e-12


def test_helpers_join_as_free_cooperators():
    # 1 cooperator, one block (trip 1), pool 10 MH: alone the finish is 11; one helper joins at t = 3 -> 7
    assert abs(run([1], [1], 1.0, [], 1, 10.0)[0] - 11.0) < 1e-12
    assert abs(run([1], [1], 1.0, [], 1, 10.0, joins=[(3.0, 1)])[0] - 7.0) < 1e-12
    # a helper joining during hauling can take a waiting block
    t, mh, fin, order, ts, who = run([1, 1], [1, 1], 5.0, [], 1, 0.0, joins=[(2.0, 1)], log=True)
    assert ts == [0.0, 2.0] and t == 7.0


def test_trip_carries_over_night_continuous_clock():
    # a 10 h trip with 8 h days ends 2 working hours into the next day: the kernel clock is in working hours
    t, mh, fin = run([1], [1], 10.0, [], 1, 0.0)
    assert t == 10.0


def test_safety_stop():
    t, mh, fin = run([1, 1], [1, 1], 10.0, [], 1, 0.0, t_max=15.0)
    assert not fin
