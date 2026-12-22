"""Wave 2 (D044): inputs and pricing of the tower-formula base (SCENARIOS.md section 3) and of tracks /
shared quarries (section 4.3).

- Faces (3.3): the land faces of site_faces.parquet with face_rank < k_quarries, in face_rank order (the v3 table
  ranks faces by mu-0.3 cost C03: the k cheapest, D043/D045), priced at mu 0.3 (C = C03, L = L_m; no rails rule); relay legs at mu 0.3 from the
  route moves of scripts/prep_routes.py (hand-off at the first route cell whose cumulative c03 >= f x C03,
  as prep_faces.route_legs). Sea faces come from the row's reference sea table (sections 3.4, 6).
- Tracks (4.3): per-move route cells; a cell is owned by the first community that tracks it.
- Neighbours beyond the built table radius (R_m 20 km in the factorial): straight-line pairs from coordinates.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import inputs as minputs
from . import mechanisms as mech
from .params import sha256_file


def routes_paths(faces_path):
    d = Path(faces_path).parent
    return d / "site_routes.json", d / "site_routes.npz", d / "site_routes_index.parquet"


def check_routes(p, faces_path):
    """The routes file must have been built from this face table with this k (prep_routes.py)."""
    js, npz, idx = routes_paths(faces_path)
    if not (js.exists() and npz.exists() and idx.exists()):
        raise FileNotFoundError(f"route moves for {faces_path} missing: run scripts/prep_routes.py "
                                f"(SCENARIOS.md 3.3 relay legs at mu 0.3, 4.3 tracks)")
    rec = json.loads(js.read_text())
    sha = sha256_file(faces_path)
    if rec["faces_sha256"] != sha or int(rec["k_quarries"]) != int(p["transport"]["k_quarries"]):
        raise ValueError(f"{js} was built from another face table or k (faces sha {rec['faces_sha256'][:12]} vs "
                         f"{sha[:12]}); rerun scripts/prep_routes.py")
    return rec


def _legs(p, c03m, lenm, C03, L):
    """Relay legs at mu 0.3 (prep_faces.route_legs rule) -> {f: (c1, l1, c2, l2, j)}; j = moves of leg 1."""
    out = {}
    cb = np.concatenate(([0], np.cumsum(c03m, dtype=np.int64)))
    lb = np.concatenate(([0.0], np.cumsum(lenm)))
    for f in p["cooperation"]["relay_fractions"]:
        j = int(np.argmax(cb >= f * C03))
        out[f] = (float(cb[j]), float(lb[j]), float(C03 - cb[j]), float(L - lb[j]), j)
    return out


def load_faces(p, paths, uids, need_moves=False):
    """Tower-base faces {UID: [face dicts]} (land in face_rank order, then the reference sea face), the per-site
    count of cheapest-k land faces present, the route-move arrays (if need_moves) and the input record."""
    fp = paths["site_faces"]
    rec = check_routes(p, fp)
    k = int(p["transport"]["k_quarries"])
    js, npz, idxp = routes_paths(fp)
    z = np.load(npz)
    c03m, lenm = z["c03"], z["len"]
    ridx = pd.read_parquet(idxp)
    rmap = {(u, int(f)): (int(a), int(n)) for u, f, a, n in zip(ridx["UID"], ridx["face_id"], ridx["ptr0"],
                                                               ridx["n_moves"])}
    df = pd.read_parquet(fp)
    df = df[(df["mode"] == "land") & df["UID"].isin(set(uids)) & (df["face_rank"] < k)]
    out = {u: [] for u in uids}
    bm = float(p["transport"]["baseline_mu"])
    for row in df.sort_values(["UID", "face_rank"]).to_dict("records"):
        u = row["UID"]
        C03, L = int(row["C03"]), float(row["L_m"])
        r = rmap.get((u, int(row["face_id"])))
        if r is None:
            if C03 != 0:
                raise ValueError(f"{u} face {row['face_id']}: no route moves (rerun prep_routes.py)")
            legs = {f: (0.0, 0.0, 0.0, 0.0, 0) for f in p["cooperation"]["relay_fractions"]}
        else:
            a, n = r
            legs = _legs(p, c03m[a:a + n], lenm[a:a + n], C03, L)
        out[u].append({"mode": "land", "rank": int(row["face_rank"]), "face_id": int(row["face_id"]),
                       "cls": str(row["source_class"]), "on_outcrop": bool(row["on_outcrop"]),
                       "L": L, "mu": bm, "rails": False, "C03": float(C03), "C": float(C03),
                       "legs": {f: v[:4] for f, v in legs.items()}, "leg_moves": {f: v[4] for f, v in legs.items()},
                       "route": r, "qx": float(row["src_x"]), "qy": float(row["src_y"]),
                       "region": int(row["face_id"])})
    counts = {u: len(v) for u, v in out.items()}
    empty = [u for u, v in out.items() if not v]
    if empty:
        raise ValueError(f"{len(empty)} sites have no land face with face_rank < {k}: {empty[:5]}")
    src = "site_faces.parquet[land face_rank<k]+routes"
    if paths.get("sea_sites_csv") is not None:
        coords = sea_face_coords(paths["sea_sites_csv"])
        for u, f in minputs.load_reference_sea_faces(paths["sea_sites_csv"], set(uids),
                                                     minputs.sea_regions_path(paths)).items():
            f["qx"], f["qy"] = coords[u]
            out[u].append(f)
        src += "+reference_sea"
    moves = None
    if need_moves:
        moves = {"cell": z["cell"], "c03": c03m.astype(np.float64), "c01": z["c01"].astype(np.float64),
                 "len": np.asarray(lenm, dtype=np.float64)}
    hashes = {"site_routes_npz": sha256_file(npz), "site_routes_index": sha256_file(idxp)}
    return out, counts, moves, src, hashes


def sea_face_coords(path):
    r = pd.read_csv(path)
    r = r[r["mode"] == "sea"]
    return {u: (float(x), float(y)) for u, x, y in zip(r["UID"], r["quarry_x"], r["quarry_y"])}


def attach_face_coords(faces, paths):
    """Quarry point of every face (handover walks, SCENARIOS.md 4.2) for faces loaded by inputs.load_faces:
    land faces from site_faces.parquet src_x/src_y, the reference sea face from quarry_x/quarry_y."""
    df = pd.read_parquet(paths["site_faces"], columns=["UID", "mode", "face_id", "src_x", "src_y"])
    xy = {(u, m, int(f)): (float(x), float(y)) for u, m, f, x, y in
          zip(df["UID"], df["mode"], df["face_id"], df["src_x"], df["src_y"])}
    sea = sea_face_coords(paths["sea_sites_csv"]) if paths.get("sea_sites_csv") is not None else {}
    for u, lst in faces.items():
        for f in lst:
            if f["mode"] == "sea" and u in sea:
                f["qx"], f["qy"] = sea[u]
            else:
                f["qx"], f["qy"] = xy[(u, f["mode"], f["face_id"])]
    return faces


class NbView:
    """Compact neighbour list of one site (C51): a slice of shared CSR arrays (index int32, dist_km, travel_h) that
    iterates / indexes as the (idx_b, dist_km, travel_h) tuples of the table path, in index order."""
    __slots__ = ("J", "DK", "TH", "a", "b")

    def __init__(self, J, DK, TH, a, b):
        self.J, self.DK, self.TH, self.a, self.b = J, DK, TH, a, b

    def __len__(self):
        return self.b - self.a

    def __iter__(self):
        a, b = self.a, self.b
        return zip(self.J[a:b].tolist(), self.DK[a:b].tolist(), self.TH[a:b].tolist())

    def __getitem__(self, k):
        if k < 0:
            k += len(self)
        if not 0 <= k < len(self):
            raise IndexError(k)
        i = self.a + k
        return int(self.J[i]), float(self.DK[i]), float(self.TH[i])


def coord_neighbours(p, sites, ps):
    """Straight-line neighbour pairs within R_m from coordinates (C51), {UID: NbView of (idx_b, dist_km, travel_h)}
    in index order (travel_h = walk, or the people sea table's time when shorter); used when R_m exceeds the
    radius of site_neighbours.parquet (the factorial's 20 km)."""
    from scipy.spatial import cKDTree
    xy = sites[["x", "y"]].to_numpy(dtype=float)
    U = sites["UID"].tolist()
    R = float(p["cooperation"]["R_m"])
    walk = float(p["transport"]["return_walk_ms"])
    pr = cKDTree(xy).query_pairs(R, output_type="ndarray")
    a, b = pr[:, 0], pr[:, 1]
    dm = np.hypot(xy[a, 0] - xy[b, 0], xy[a, 1] - xy[b, 1])
    keep = dm <= R
    a, b, dm = a[keep], b[keep], dm[keep]
    th = dm / walk / 3600.0
    if ps:
        for k in range(len(a)):
            t = ps.get((U[a[k]], U[b[k]]), ps.get((U[b[k]], U[a[k]])))
            if t is not None and t < th[k]:
                th[k] = t
    src = np.concatenate([a, b])
    dst = np.concatenate([b, a])
    order = np.lexsort((dst, src))
    J = dst[order].astype(np.int32)
    DK = (np.concatenate([dm, dm]) / 1000.0)[order]
    TH = np.concatenate([th, th])[order]
    ptr = np.searchsorted(src[order], np.arange(len(U) + 1))
    del pr, src, dst, order
    return {u: NbView(J, DK, TH, int(ptr[i]), int(ptr[i + 1])) for i, u in enumerate(U)}


class Tracks:
    """Track cells (SCENARIOS.md 4.3). Route moves are keyed by their departing cell; owner[cell] = index of the
    community that tracked it (-1 = none). Route cost with tracks for a community whose usable owners are U:
      mu 0.3 crews: track cells max(min_per_m x len, c01 x track_mu / baseline_mu), other cells c03;
      mu 0.1 crews: track cells c01, other cells max(min_per_m x len, c03 x baseline_mu / track_mu)."""

    def __init__(self, p, moves):
        uniq, inv = np.unique(moves["cell"], return_inverse=True)
        self.cid = inv.astype(np.int32)
        self.c03, self.c01, self.len = moves["c03"], moves["c01"], moves["len"]
        self.owner = np.full(len(uniq), -1, dtype=np.int32)
        c = p["cooperation"]
        tm, bm = float(c["track_mu"]), float(p["transport"]["baseline_mu"])
        mpm = float(p["tower_base"]["track_min_flatm_per_m"])
        # per-move costs of the two crews on a tracked / untracked cell (constant per move)
        self.a_trk = np.maximum(mpm * self.len, self.c01 * tm / bm)
        self.b_off = np.maximum(mpm * self.len, self.c03 * bm / tm)

    def claim(self, a, b, who):
        """Track the not-yet-tracked cells of moves [a, b) for `who`; returns their length (m)."""
        ids = self.cid[a:b]
        new = self.owner[ids] < 0
        if not new.any():
            return 0.0
        self.owner[ids[new]] = who
        return float(self.len[a:b][new].sum())

    def costs(self, a, b, usable):
        """(C for mu 0.3 crews, C for mu 0.1 crews) over moves [a, b), or None if no usable tracked cell."""
        if b <= a or not usable:
            return None
        own = self.owner[self.cid[a:b]]
        if not (own >= 0).any():
            return None
        u = np.isin(own, np.fromiter(usable, dtype=np.int32))
        if not u.any():
            return None
        ca = float(np.where(u, self.a_trk[a:b], self.c03[a:b]).sum())
        cb = float(np.where(u, self.c01[a:b], self.b_off[a:b]).sum())
        return ca, cb


def transport_mh(p, d, face, masses, party, ri, tracks=None, usable=None):
    """Tower-base transport (SCENARIOS.md 3.3, 4.3, 6). Returns (leg1 MH, leg2 MH, hoist MH, pieces, cuts).
    Land: no splitting; crew = ceil(m / pull_kg_per_person); whole route max(C,min_haul)/drag + max(L,min_haul)/walk +
    load_unload; relay legs C/drag + L/walk + load_unload/2 at mu 0.3. With usable tracked cells on a leg the
    cheaper of the mu 0.3 crews and the mu 0.1 crews (pull f_person_kgf / track_mu) is taken.
    Sea face: blocks split so that no piece exceeds payload_kg and no crew exceeds the work party (C43)."""
    tr = p["transport"]
    pull = float(tr["pull_kg_per_person"])
    if face["mode"] == "sea":
        k = mech.split_counts(masses, pull, party, p["sea"]["payload_kg"])
        pieces = np.repeat(masses / k, k)
        crew = mech.crews(pieces, pull)
        trip = mech.trip_h_sea(p, d, face["C1"], face["L1"], face["C2"], face["L2"], face["sea_km"])
        hoist = d["hoist_ph_per_block_m"] * face["hoist_m"] * len(pieces)
        return 0.0, float(np.sum(crew) * trip) + mech.sea_load_mh(p, pieces), float(hoist), pieces, \
            int(np.sum(k - 1))  # ADD-4 L3: loading per tonne at the two landings
    crew_a = float(np.sum(mech.crews(masses, pull)))
    pull_b = float(tr["f_person_kgf"]) / float(p["cooperation"]["track_mu"])
    crew_b = None
    r = face.get("route")

    def leg(C, L, a, b, fn):
        nonlocal crew_b
        mh = crew_a * fn(p, C, L)
        if tracks is not None and r is not None:
            cs = tracks.costs(r[0] + a, r[0] + b, usable)
            if cs is not None:
                if crew_b is None:
                    crew_b = float(np.sum(mech.crews(masses, pull_b)))
                mh = min(crew_a * fn(p, cs[0], L), crew_b * fn(p, cs[1], L))
        return mh

    n = r[1] if r is not None else 0
    if ri == 0:  # ADD-4 L3: + loading per tonne (half on each relay leg)
        return 0.0, leg(face["C"], face["L"], 0, n, mech.trip_h_land) + mech.load_mh(p, masses), 0.0, masses, 0
    f = p["cooperation"]["relay_fractions"][ri - 1]
    c1, l1, c2, l2 = face["legs"][f]
    j = face["leg_moves"][f]
    return (leg(c1, l1, 0, j, mech.trip_h_leg) + mech.load_mh(p, masses, 0.5),
            leg(c2, l2, j, n, mech.trip_h_leg) + mech.load_mh(p, masses, 0.5), 0.0, masses, 0)
