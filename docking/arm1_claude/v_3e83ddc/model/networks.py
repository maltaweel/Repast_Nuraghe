"""Wave 2 (D044): pre-existing networks (SCENARIOS.md section 7, `networks.*`).

Group memberships, hubs and small-world ties are READ from data/inputs/extra/ (README.md section 4); k-means and
rewiring are never recomputed. The other shapes follow from the group tables by the deterministic rules of
section 7. Ties are undirected, without self ties, identical in every seed.

Tie sets: `all` (every stage) or `stone` (quarry + dress), `move` (relay leg 1 + transport), `build`.
Adjacency: a tuple of sorted neighbour indices per site (site-file order = index).
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

STAGE_SET = {"quarry": "stone", "dress": "stone", "transport": "move", "build": "build"}
SHAPES = ("hub", "chain", "complete", "smallworld")  # + kmeshK
GROUPS = ("G3_canton", "G5", "G9_verify", "G20_system", "G50", "G133_tribe")
REGIONS = ("north", "central", "south", "dense")


def _xy(sites):
    return sites["x"].to_numpy(dtype=float), sites["y"].to_numpy(dtype=float)


def hub_of(members, towers, x, y):
    """Section 7 hub rule: the member with most towers; ties broken by least total distance to the others
    (then by index)."""
    m = np.asarray(sorted(members))
    t = towers[m]
    cand = m[t == t.max()]
    if len(cand) == 1:
        return int(cand[0])
    best = None
    for c in cand:
        tot = float(np.sum(np.hypot(x[m] - x[c], y[m] - y[c])))
        if best is None or (tot, c) < best:
            best = (tot, int(c))
    return best[1]


def _knearest(members, K, x, y):
    """Each member tied to its K nearest members: scipy cKDTree query within the group (members in index order),
    self dropped; equal distances in the tree's order. This order reproduces the kmesh4 base of every provided
    small-world file (non-rewired ties) exactly (tests/test_wave2_networks.py, C50)."""
    from scipy.spatial import cKDTree
    m = np.asarray(sorted(members))
    P = np.column_stack([x[m], y[m]])
    _d, nn = cKDTree(P).query(P, k=min(len(m), K + 1))
    ties = set()
    for a in range(len(m)):
        row = [int(j) for j in np.atleast_1d(nn[a]) if int(j) != a][:K]
        for b in row:
            A, B = int(m[a]), int(m[b])
            ties.add((min(A, B), max(A, B)))
    return ties


def _chain(members, hub, x, y):
    """Greedy nearest-neighbour path from the hub (ties by index)."""
    left = set(int(v) for v in members)
    cur = int(hub)
    left.discard(cur)
    ties = set()
    while left:
        cand = np.array(sorted(left))
        d = np.hypot(x[cand] - x[cur], y[cand] - y[cur])
        nxt = int(cand[np.lexsort((cand, d))[0]])
        ties.add((min(cur, nxt), max(cur, nxt)))
        left.discard(nxt)
        cur = nxt
    return ties


def group_file(spec, root, net):
    g = spec["groups"]
    if g not in GROUPS:
        raise ValueError(f"networks groups {g!r} not in {GROUPS}")
    base = Path(root) / net["inputs_dir"]
    sf = spec.get("seed_from")
    if sf is not None:
        if g != "G20_system" or sf not in ("on_outcrop", "off_outcrop"):
            raise ValueError(f"seed_from={sf!r} is defined only for G20_system on_outcrop/off_outcrop (section 7)")
        # D061: the on/off-outcrop seeded groups come from extra_v15b (on-outcrop stone rule; NID9220200)
        return Path(root) / net.get("seed_inputs_dir", net["inputs_dir"]) / f"network_groups_G20_system_seed_{sf}.csv"
    return base / f"network_groups_{g}.csv"


def ties_for_spec(spec, sites, root, net, files):
    """Set of undirected ties (a, b), a < b, of one tie-set spec (section 7)."""
    if spec is None:
        return set()  # networks.all=none: no ties at all (P_none)
    x, y = _xy(sites)
    n = len(sites)
    idx_of = {u: i for i, u in enumerate(sites["UID"])}
    towers = sites["TWR_N"].to_numpy()
    if "partners" in spec:
        ties = _knearest(range(n), int(spec["partners"]), x, y)  # N nearest island-wide (as kmeshK, no groups)
    else:
        shape = spec.get("shape")
        gf = group_file(spec, root, net)
        files[str(gf)] = gf
        gt = pd.read_csv(gf)
        if set(gt["UID"]) != set(sites["UID"]):
            if not set(sites["UID"]) <= set(gt["UID"]):
                raise ValueError(f"{gf} does not cover the run's sites")
        gt = gt[gt["UID"].isin(idx_of)]
        gi = np.array([idx_of[u] for u in gt["UID"]])
        groups = {}
        for i, gl in zip(gi, gt["group"].to_numpy()):
            groups.setdefault(int(gl), []).append(int(i))
        hubflag = dict(zip(gi, gt["hub"].to_numpy())) if "hub" in gt else {}
        ties = set()
        if shape == "smallworld":
            tf = Path(root) / net["inputs_dir"] / f"network_ties_{spec['groups']}_smallworld.csv"
            if spec.get("seed_from") is not None:
                raise ValueError("smallworld ties are provided only for the plain groupings")
            files[str(tf)] = tf
            tt = pd.read_csv(tf)
            for a, b in zip(tt["UID_A"], tt["UID_B"]):
                if a in idx_of and b in idx_of:
                    ia, ib = idx_of[a], idx_of[b]
                    if ia != ib:
                        ties.add((min(ia, ib), max(ia, ib)))
        elif spec["groups"] == "G133_tribe" and shape == "hub":
            # a star in each canton around its hub, plus the tribe hub (hub of the canton hubs) tied to every
            # canton hub (README section 4: `hub` marks the canton hubs)
            canton = dict(zip(gi, gt["canton_group"].to_numpy()))
            for _gl, mem in sorted(groups.items()):
                cant = {}
                for i in mem:
                    cant.setdefault(int(canton[i]), []).append(i)
                chubs = []
                for _c, cm in sorted(cant.items()):
                    hs = [i for i in cm if hubflag.get(i, 0) == 1]
                    h = hs[0] if len(hs) == 1 else hub_of(cm, towers, x, y)
                    chubs.append(h)
                    ties |= {(min(h, i), max(h, i)) for i in cm if i != h}
                th = hub_of(chubs, towers, x, y)
                ties |= {(min(th, h), max(th, h)) for h in chubs if h != th}
        else:
            for _gl, mem in sorted(groups.items()):
                if len(mem) < 2:
                    continue
                if shape == "complete":
                    ms = sorted(mem)
                    ties |= {(a, b) for k, a in enumerate(ms) for b in ms[k + 1:]}
                elif shape in ("hub", "chain"):
                    if spec["groups"] == "G133_tribe":  # tribe hub = hub of its canton hubs (README section 4)
                        hs = [i for i in mem if hubflag.get(i, 0) == 1]
                        h = hub_of(hs or mem, towers, x, y)
                    else:
                        hs = [i for i in mem if hubflag.get(i, 0) == 1]
                        h = hs[0] if len(hs) == 1 else hub_of(mem, towers, x, y)
                    if shape == "hub":
                        ties |= {(min(h, i), max(h, i)) for i in mem if i != h}
                    else:
                        ties |= _chain(mem, h, x, y)
                elif shape and re.fullmatch(r"kmesh(\d+)", shape):
                    ties |= _knearest(mem, int(shape[5:]), x, y)
                else:
                    raise ValueError(f"networks shape {shape!r} not defined (section 7)")
    reg = spec.get("region")
    if reg is not None:
        keep = region_mask(reg, x, y, net)
        ties = {(a, b) for a, b in ties if keep[a] and keep[b]}
    return ties


def region_mask(reg, x, y, net):
    """north: y >= q(2/3); central: q(1/3) <= y < q(2/3); south: y < q(1/3) (np.quantile, linear);
    dense: 30 km cells (floor(x / cell), floor(y / cell)) whose site count is above the 2/3 quantile of the
    occupied cells' counts (C50)."""
    if reg not in REGIONS:
        raise ValueError(f"networks region {reg!r} not in {REGIONS}")
    if reg == "dense":
        cm = float(net["density_cell_m"])
        cx, cy = np.floor(x / cm).astype(np.int64), np.floor(y / cm).astype(np.int64)
        keys = cx * 1_000_003 + cy
        u, inv, cnt = np.unique(keys, return_inverse=True, return_counts=True)
        thr = np.quantile(cnt, 2.0 / 3.0)
        return cnt[inv] > thr
    q1, q2 = np.quantile(y, [1.0 / 3.0, 2.0 / 3.0])
    if reg == "north":
        return y >= q2
    if reg == "central":
        return (y >= q1) & (y < q2)
    return y < q1


def build(p, sites, root):
    """{stage set: adjacency} for 'stone', 'move', 'build' and an info dict (tie counts, input files)."""
    net = p["networks"]
    per = {k: net.get(k) for k in ("stone", "move", "build")}
    separate = any(isinstance(v, dict) and v for v in per.values())
    files = {}
    cache = {}
    adj, info = {}, {}
    n = len(sites)
    for s in ("stone", "move", "build"):
        spec = per[s] if separate else net.get("all")
        if separate and not (isinstance(spec, dict) and spec):
            raise ValueError(f"networks.{s} not set while other stage sets are (section 7)")
        if not separate and isinstance(spec, dict) and not spec:
            raise ValueError("networks.on=true needs networks.all (groups+shape, partners, or none) or stage sets")
        key = repr(sorted(spec.items())) if isinstance(spec, dict) else repr(spec)
        if key not in cache:
            ties = ties_for_spec(spec, sites, root, net, files)
            nb = [[] for _ in range(n)]
            for a, b in sorted(ties):
                nb[a].append(b)
                nb[b].append(a)
            cache[key] = (tuple(tuple(v) for v in nb), len(ties))
        adj[s] = cache[key][0]
        info[s] = {"spec": spec, "ties": cache[key][1]}
    return adj, info, files


def bfs(adj, src, reach, removed=None):
    """Sites within `reach` hops of src along ties (neighbours in index order): {site: (hops, parent)}."""
    seen = {src: (0, -1)}
    front = [src]
    for h in range(1, int(reach) + 1):
        nxt = []
        for u in front:
            for v in adj[u]:
                if v in seen:
                    continue
                if removed and (min(u, v), max(u, v)) in removed:
                    continue
                seen[v] = (h, u)
                nxt.append(v)
        front = nxt
    del seen[src]
    return seen


def broker_mh(p, path_nodes, x, y):
    """Section 7: each onward hop (beyond the first) sends broker_people walking there and back."""
    net = p["networks"]
    walk = float(p["transport"]["return_walk_ms"])
    mh = 0.0
    for a, b in zip(path_nodes[1:-1], path_nodes[2:]):
        mh += float(net["broker_people"]) * 2.0 * math.hypot(x[a] - x[b], y[a] - y[b]) / walk / 3600.0
    return mh
