"""Engine B per-site draws (SCENARIOS.md 19.2, 19.3) and the event-driven site kernel (19.1, 19.4).

Site stream default_rng([seed, uid_int]), in this order:
  1. U ~ uniform(0.9, 1.1)                       -> builders B (19.2)
  2. the blocks, in chunks of int(target/450)+16 -> lognormal(ln(median mf), sigma) clipped to [min mf, max mf]
  3. patchwork only: one random()                -> p = 1 if < site_coop_prob else 0
  4. random(B)                                   -> builder i cooperates if its draw < p (drawn even when p is 0 or 1)
"""
from __future__ import annotations

import math
import re

import numpy as np
from numba import njit



# Copies of engine A helpers (model/mechanisms.py, same code), kept here so that concurrent edits of model/ cannot
# change engine B.
def uid_int(uid):
    """Numeric part of the site UID (e.g. NID9067800 -> 9067800)."""
    m = re.search(r"(\d+)", str(uid))
    if not m:
        raise ValueError(f"UID {uid!r} has no numeric part")
    return int(m.group(1))


def split_counts(masses, pull_kg, party, payload_kg=None):
    """Fewest equal pieces k per block so that ceil(mass/k/pull) <= party (and mass/k <= payload on sea sites),
    starting from k = ceil(m / (pull party)) and increasing where needed (19.3)."""
    k = np.maximum(1, np.ceil(masses / (pull_kg * party))).astype(np.int64)
    if payload_kg is not None:
        k = np.maximum(k, np.ceil(masses / payload_kg).astype(np.int64))
    while True:
        bad = np.ceil(masses / k / pull_kg) > party
        if payload_kg is not None:
            bad |= (masses / k) > payload_kg
        if not bad.any():
            return k
        k = k + bad.astype(np.int64)


def builders(p, towers, u):
    b = p["daybased"]
    lo, hi = b["builders_clamp"]
    b0 = round(b["builders_base"] + b["builders_per_extra_tower"] * (int(towers) - 1))
    return int(min(hi, max(lo, round(b0 * u))))


def draw_blocks(rng, p, target_kg, mf):
    """19.3 / 3.3: chunks of int(target / 450) + 16 until the cumulative mass reaches the target (crossing block
    included). The whole last chunk is consumed from the stream."""
    s, b = p["stone"], p["daybased"]
    mu = math.log(float(s["block_median_kg"]) * mf)
    lo, hi = float(s["block_min_kg"]) * mf, float(s["block_max_kg"]) * mf
    chunk = int(target_kg / float(b["chunk_divisor_kg"])) + int(b["chunk_extra"])
    parts, total = [], 0.0
    while total < target_kg:
        m = np.clip(rng.lognormal(mu, float(s["block_sigma"]), chunk), lo, hi)
        parts.append(m)
        total += float(m.sum())
    m = np.concatenate(parts)
    cum = np.cumsum(m)
    n = int(np.searchsorted(cum, target_kg, side="left")) + 1
    return m[:n]


def site_draws(p, seed, uidn, towers, target_kg, mf):
    """Returns (B, masses, coop bool[B], p_site)."""
    b = p["daybased"]
    rng = np.random.default_rng([seed, uidn])
    lo, hi = b["builders_factor"]
    u = float(rng.uniform(lo, hi))
    B = builders(p, towers, u)
    masses = draw_blocks(rng, p, target_kg, mf)
    if b["site_coop_prob"] is not None:
        p_site = 1.0 if float(rng.random()) < float(b["site_coop_prob"]) else 0.0
    else:
        p_site = float(b["p_coop"])
    coop = rng.random(B) < p_site
    return B, masses, coop, p_site


def households(coop, hs):
    """19.4: consecutive groups of hs builders; each group with at least one non-cooperator forms one crew of its
    non-cooperating members. Returns the crew sizes in household index order."""
    nc = ~coop
    sizes = [int(nc[i:i + hs].sum()) for i in range(0, len(coop), hs)]
    return np.array([s for s in sizes if s > 0], dtype=np.int64)


def pieces(p, masses, pull, maxcrew, sea, oxen):
    """19.3 splitting. Returns (piece masses, crew per piece, n_splits). Oxen: 2 men per block, no splits."""
    if oxen:
        return masses, np.full(len(masses), int(p["daybased"]["oxen"]["men_per_team"]), dtype=np.int64), 0
    payload = float(p["sea"]["payload_kg"]) if sea else None
    k = split_counts(masses, pull, maxcrew, payload)
    pm = np.repeat(masses / k, k)
    crew = np.ceil(pm / pull).astype(np.int64)
    return pm, crew, int(np.sum(k - 1))


def yokes(p, masses, mu):
    """19.6 oxen: fewest y with y x 2 x 515 N x eff[min(y,3) - 1] >= m x 9.81 x mu."""
    ox = p["daybased"]["oxen"]
    eff = ox["eff"]
    need = masses * float(ox["g"]) * float(mu)
    out = np.empty(len(masses), dtype=np.int64)
    for j, f in enumerate(need):
        y = 1
        while y * ox["oxen_per_yoke"] * ox["yoke_force_n"] * eff[min(y, len(eff)) - 1] < f:
            y += 1
        out[j] = y
    return out


@njit(cache=True)
def simulate(crew, mass, trip, hh, n_coop, pool, t0, join_t, join_n, t_max, log_j, log_t, log_who):
    """simulate_load without per-tonne loading (load_mh = 0): the 19.4 kernel as before ADD-4 L3."""
    return simulate_load(crew, mass, trip, np.zeros(crew.shape[0]), hh, n_coop, pool, t0, join_t, join_n, t_max,
                         log_j, log_t, log_who)


@njit(cache=True)
def simulate_load(crew, mass, trip, load_mh, hh, n_coop, pool, t0, join_t, join_n, t_max, log_j, log_t, log_who):
    """Event-driven site schedule on the working-hour clock (nights collapsed: a trip running past H carries
    into the next morning, so the clock is continuous in working hours).

    crew[j], mass[j]: pieces in draw order; trip: hours per crew trip (same for every piece of a site);
    load_mh[j]: ADD-4 L3 load + unload person-hours of piece j (load_ph_per_t x tonnes), done by the crew that
    drags it: its trip lasts trip + load_mh[j] / people and books people x trip + load_mh[j] transport MH;
    hh: non-cooperating household crew sizes (index order); n_coop: cooperators; pool: pool target MH;
    join_t / join_n: helpers joining as free cooperators (sorted times, counts).
    log_j / log_t / log_who: if of length len(crew), the dispatch order (piece, start time, household index or -1
    for cooperators) is written there (tests); pass empty arrays otherwise.
    Returns (t_finish, mh_transport, finished, pool_done_at_last_delivery, t_last_delivery)."""
    n = crew.shape[0]
    M = 0.0
    cmax = 0
    for j in range(n):
        M += mass[j]
        if crew[j] > cmax:
            cmax = crew[j]
    # per-crew queues in draw order (counting sort)
    cnt = np.zeros(cmax + 2, dtype=np.int64)
    for j in range(n):
        cnt[crew[j]] += 1
    start = np.zeros(cmax + 2, dtype=np.int64)
    for c in range(1, cmax + 2):
        start[c] = start[c - 1] + cnt[c - 1]
    head = start.copy()
    end = start + cnt
    q = np.empty(n, dtype=np.int64)
    fill = start.copy()
    for j in range(n):
        q[fill[crew[j]]] = j
        fill[crew[j]] += 1
    nh = hh.shape[0]
    hfree = np.ones(nh, dtype=np.bool_)
    free_hh_members = 0
    for h in range(nh):
        free_hh_members += hh[h]
    te = np.empty(n, dtype=np.float64)
    tw = np.empty(n, dtype=np.int64)
    tp = np.empty(n, dtype=np.int64)
    tm = np.empty(n, dtype=np.float64)
    qh = 0
    qt = 0
    free_coop = n_coop
    t = t0
    delivered = 0.0
    done = 0.0
    nj = join_t.shape[0]
    jn = 0
    nd = 0
    ndel = 0
    mh_tr = 0.0
    while True:
        # dispatch, repeated until nothing fits
        while nd < n:
            maxhh = 0
            for h in range(nh):
                if hfree[h] and hh[h] > maxhh:
                    maxhh = hh[h]
            capc = free_coop if free_coop > maxhh else maxhh
            if capc <= 0:
                break
            lim = capc if capc < cmax else cmax
            bi = n
            bc = 0
            for c in range(1, lim + 1):
                if head[c] < end[c]:
                    j = q[head[c]]
                    if j < bi:
                        bi = j
                        bc = c
            if bc == 0:
                break
            head[bc] += 1
            nd += 1
            who = -1
            for h in range(nh):
                if hfree[h] and hh[h] >= bc:
                    who = h
                    break
            if who >= 0:
                hfree[who] = False
                ppl = hh[who]
                free_hh_members -= ppl
            else:
                ppl = bc
                free_coop -= bc
            mh_tr += ppl * trip + load_mh[bi]
            if log_j.shape[0] == n:
                log_j[qt] = bi
                log_t[qt] = t
                log_who[qt] = who
            te[qt] = t + trip + load_mh[bi] / ppl
            tw[qt] = who
            tp[qt] = ppl
            tm[qt] = mass[bi]
            qt += 1
        if ndel == n:
            break
        tn = np.inf
        if qh < qt:
            tn = te[qh]
        if jn < nj and join_t[jn] < tn:
            tn = join_t[jn]
        if tn == np.inf or tn > t_max:
            return t, mh_tr, False, done, t
        w = free_coop + free_hh_members
        cap = pool * delivered / M
        if done < cap:
            done = min(cap, done + w * (tn - t))
        t = tn
        while qh < qt and te[qh] <= t:
            if tw[qh] >= 0:
                hfree[tw[qh]] = True
                free_hh_members += tp[qh]
            else:
                free_coop += tp[qh]
            delivered += tm[qh]
            ndel += 1
            qh += 1
        while jn < nj and join_t[jn] <= t:
            free_coop += join_n[jn]
            jn += 1
    # every piece delivered at t; the pool may still run (interpolated finish)
    t_last = t
    done_last = done
    while done < pool:
        w = free_coop + free_hh_members
        tf = t + (pool - done) / w
        if jn < nj and join_t[jn] < tf:
            done += w * (join_t[jn] - t)
            t = join_t[jn]
            free_coop += join_n[jn]
            jn += 1
        else:
            t = tf
            done = pool
    if t > t_max:
        return t, mh_tr, False, done_last, t_last
    return t, mh_tr, True, done_last, t_last
