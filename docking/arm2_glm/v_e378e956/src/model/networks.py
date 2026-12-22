"""Pre-existing networks (SCENARIOS.md 7): tie sets from the provided group tables.

Group tables come from data/inputs/extra/network_groups_<group>.csv (authoritative: the
reference's frozen generator code, checked against its per-design outputs). Tie shapes
are DERIVED from the group tables by the section 7 rules:
- hub: every member tied to the member with most towers (ties broken by least total
  distance to the others; the group table's hub column marks it);
- chain: greedy nearest-neighbour path from the hub;
- kmeshK: each member tied to its K nearest members;
- complete: all pairs;
- smallworld: read from the provided tie list (rewiring already applied);
- G133 + hub: a star in each canton around its canton hub, plus the tribe hub tied to
  every canton hub.
Ties are undirected, no self ties. networks.all.partners=N: each site's N nearest sites
island-wide (no groups). Region filters (north/central/south/dense) keep only ties with
both ends in the region. reach=k: requests may go up to k hops (BFS, neighbours in index
order); candidates ordered by (hops, distance, index).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
EXTRA = (ROOT / "../data/inputs/extra").resolve()


@dataclass
class TieSet:
    """Adjacency as sorted neighbour lists (index-ordered) per stage role."""
    adj_all: list[set]
    adj_stone: list[set]      # quarry + dress
    adj_move: list[set]       # relay leg 1 + transport
    adj_build: list[set]      # build
    reach: int = 1

    def neighbours_within(self, i: int, role: str, hops: int) -> list[int]:
        """BFS to `hops` hops; neighbours in index order; returns hop-ordered list
        [(hops, index)] sorted by (hops, index)."""
        adj = {"all": self.adj_all, "stone": self.adj_stone,
               "move": self.adj_move, "build": self.adj_build}[role]
        seen = {i}
        frontier = [i]
        out = []
        for h in range(1, hops + 1):
            nxt = []
            for x in frontier:
                for y in sorted(adj[x]):
                    if y not in seen:
                        seen.add(y)
                        nxt.append(y)
                        out.append((h, y))
            frontier = nxt
            if not frontier:
                break
        return sorted(out)


def load_groups(group: str) -> pd.DataFrame:
    f = EXTRA / f"network_groups_{group}.csv"
    return pd.read_csv(f)


def load_smallworld(group: str, uid_to_idx: dict) -> list[tuple[int, int]]:
    f = EXTRA / f"network_ties_{group}_smallworld.csv"
    ties = pd.read_csv(f)
    return [(uid_to_idx[a], uid_to_idx[b])
            for a, b in zip(ties["UID_A"], ties["UID_B"])]


def shape_ties(group_df: pd.DataFrame, shape: str, coords: np.ndarray,
               towers: np.ndarray, uid_to_idx: dict) -> list[tuple[int, int]]:
    """Ties of one shape from the group table (section 7 rules)."""
    ties: set[tuple[int, int]] = set()
    # G133 + hub: a star in each canton around its canton hub, plus the tribe hub
    # (hub of the canton hubs) tied to every canton hub (section 7)
    if shape == "hub" and "canton_group" in group_df.columns:
        canton_hub = {}
        for u, cg, h in zip(group_df["UID"], group_df["canton_group"], group_df["hub"]):
            if int(h) == 1:
                canton_hub[int(cg)] = uid_to_idx[u]
        for cg, h_idx in canton_hub.items():
            for u, cg2 in zip(group_df["UID"], group_df["canton_group"]):
                if int(cg2) == cg:
                    i = uid_to_idx[u]
                    if i != h_idx:
                        ties.add(_ord(h_idx, i))
        if canton_hub:
            dists = []
            for h_idx in canton_hub.values():
                tot = sum(np.hypot(coords[h_idx][0] - coords[j][0],
                                   coords[h_idx][1] - coords[j][1])
                          for j in canton_hub.values())
                dists.append((tot, h_idx))
            tribe_hub = min(dists)[1]
            for h_idx in canton_hub.values():
                if h_idx != tribe_hub:
                    ties.add(_ord(tribe_hub, h_idx))
        return sorted(ties)
    hub_of = {u: int(h) for u, h in zip(group_df["UID"], group_df["hub"])} \
        if "hub" in group_df else {}
    for g, members in group_df.groupby("group"):
        idx = sorted(uid_to_idx[u] for u in members["UID"])
        if shape == "complete":
            for a in range(len(idx)):
                for b in range(a + 1, len(idx)):
                    ties.add(_ord(idx[a], idx[b]))
        elif shape == "hub":
            # the group table's hub column marks the hub member (1 = hub)
            hubs = [i for u, i in zip(members["UID"], idx) if hub_of.get(u) == 1]
            h = hubs[0] if hubs else idx[0]
            for i in idx:
                if i != h:
                    ties.add(_ord(h, i))
        elif shape == "chain":
            hubs = [i for u, i in zip(members["UID"], idx) if hub_of.get(u) == 1]
            cur = hubs[0] if hubs else idx[0]
            rest = set(idx) - {cur}
            while rest:
                d = [((coords[cur][0] - coords[i][0]) ** 2 +
                      (coords[cur][1] - coords[i][1]) ** 2, i) for i in rest]
                nxt = min(d)[1]
                ties.add(_ord(cur, nxt))
                rest.discard(nxt)
                cur = nxt
        elif shape.startswith("kmesh"):
            K = int(shape[5:])
            for i in idx:
                d = sorted((((coords[i][0] - coords[j][0]) ** 2 +
                             (coords[i][1] - coords[j][1]) ** 2, j)
                            for j in idx if j != i))[:K]
                for _, j in d:
                    ties.add(_ord(i, j))
        else:
            raise ValueError(f"unknown network shape {shape}")
    return sorted(ties)


def _ord(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def build_tie_sets(p: dict, coords: np.ndarray, towers: np.ndarray,
                   uid_to_idx: dict) -> TieSet | None:
    """Build the tie sets for a networks.* configuration; None when networks.off."""
    on = p.get("networks", {}).get("on")
    if not on:
        return None

    def adj_from(ties):
        adj = [set() for _ in range(len(coords))]
        for a, b in ties:
            adj[a].add(b)
            adj[b].add(a)
        return adj

    def group_ties(group: str, shape: str) -> list[tuple[int, int]]:
        gdf = load_groups(group)
        if shape == "smallworld":
            return load_smallworld(group, uid_to_idx)
        return shape_ties(gdf, shape, coords, towers, uid_to_idx)

    def apply_region(ties, region):
        if region in (None, "", "none"):
            return ties
        y = coords[:, 1]
        if region == "dense":
            cell = (coords[:, 0] // 30_000).astype(int) * 10_000 + \
                   (coords[:, 1] // 30_000).astype(int)
            counts = pd.Series(cell).value_counts()
            thr = counts.quantile(2 / 3)
            dense_cells = set(counts[counts > thr].index)
            keep = np.array([c in dense_cells for c in cell])
        elif region == "north":
            keep = y >= np.quantile(y, 2 / 3)
        elif region == "central":
            keep = (y >= np.quantile(y, 1 / 3)) & (y <= np.quantile(y, 2 / 3))
        elif region == "south":
            keep = y < np.quantile(y, 1 / 3)
        else:
            raise ValueError(f"unknown region {region}")
        return [(a, b) for a, b in ties if keep[a] and keep[b]]

    spec = p["networks"]
    reach = int(spec.get("reach", 1))
    # OP072-F1: the harness nests overrides (networks.all.groups -> spec["all"]["groups"]);
    # read the nested form, falling back to the flat spellings
    def _get(flat_key):
        cur = spec
        for part in flat_key.split("."):
            if not isinstance(cur, dict) or cur.get(part) is None:
                return None
            cur = cur[part]
        return cur
    region = _get("all.region") if _get("all.region") else None
    if spec.get("all", 1) is None:          # networks.all=none: no ties (P_none)
        empty = [set() for _ in range(len(coords))]
        return TieSet(empty, empty, empty, empty, reach)
    if _get("all.partners"):
        N = int(_get("all.partners"))
        from scipy.spatial import cKDTree
        tree = cKDTree(coords)
        pairs = set()
        d, nn = tree.query(coords, k=N + 1)
        for i, row in enumerate(nn):
            for j in row[1:]:
                pairs.add(_ord(i, int(j)))
        ties = apply_region(sorted(pairs), region)
        adj = adj_from(ties)
        return TieSet(adj, adj, adj, adj, reach)

    def one_role(prefix):
        g = _get(f"{prefix}.groups")
        if not g:
            return None
        return group_ties(g, _get(f"{prefix}.shape") or "kmesh4")

    t_all = one_role("all")
    if t_all is None:
        # stone/move/build splits (roles with no tie set fall back to all's)
        t_all = one_role("stone") or one_role("move") or one_role("build") or []
    t_all = apply_region(t_all, region)
    t_stone = apply_region(one_role("stone") or t_all, region)
    t_move = apply_region(one_role("move") or t_all, region)
    t_build = apply_region(one_role("build") or t_all, region)
    return TieSet(adj_from(t_all), adj_from(t_stone), adj_from(t_move),
                  adj_from(t_build), reach)
