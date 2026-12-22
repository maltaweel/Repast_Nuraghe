#!/usr/bin/env python3
"""Stone-sourcing assignment (memory-lean, per-class subprocess design).

WARNING (D-032a): data/used/sourcing.csv is a GATE-PASSED input (sha 0875572d...).
Rebuilding it requires the lead's re-check BEFORE anything builds on it; the R306 session
rewrote two rows as a side effect and both were wrong against the reference. Never
overwrite a gate-passed table silently.

The container is cgroup-capped at 8 GB, so each class's Dijkstra runs in its own process,
writes a float32 dist memmap, and exits. A driver orchestrates and assembles.

Implements STONE_RULE.md (D-015) + min_haul 100 flatm (D-016):
- directed anisotropic graph: edge u -> neighbour k costs band_k[u] (flatm), 0 = no move;
- per class: single-source Dijkstra from a virtual super node (0-cost edges into every
  outcrop cell of that class) = min-field over the class's outcrop cells;
- per site: min over the classes in its stone_set; floor at min_haul_flatm = 100;
- sites on no-move/nodata cells snap within 600 m (flagged); unreachable sites keep a
  local quarry at min_haul (flagged).

Modes:
  site-nodes            write cache/site_nodes.csv (uid, cell_id, node, snap flags)
  dist --class C        write cache/dist_C.npy for class C
  winners               pick each site's class from the dist memmaps
  pred --class C        write cache/quarry_C.csv (quarry cell per site won by C)
  haul --class C        pred + re-price each site's winning mu 0.3 route at its own mu
                        (0.38 dry / 0.1 rails when the dry route exceeds 1,000 m) and
                        record C30, C38, C01, real metres; written into quarry_C.csv
  assemble              write data/used/sourcing.csv + summary
  haul38 --class C      mode_haul variant that ROUTES on the mu 0.38 surface (same
                        topology, per-edge cost = mu38[band, source cell]): the walked
                        route is the site's cheapest dry-ground haul, so L38 is the
                        quantity the >1,000 m rails rule actually needs. Writes
                        cache/haul38_C.csv (uid, L38, C38w, qx38, qy38).
  haul38-all            driver: run haul38 for every class, one subprocess per class
  haul38-assemble       write data/used/haul_len38.csv from cache/haul38_*.csv
"""
from __future__ import annotations

import argparse
import gc
import os
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import yaml
from rasterio.features import rasterize
from scipy.sparse import csr_matrix
import scipy.sparse as sp
import scipy.sparse.csgraph as csg

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(os.environ.get("NURAGHE_CACHE_DIR", ROOT / "data/used/cache"))
SETS_FILE = os.environ.get("NURAGHE_SETS_FILE", "")
# Band order: documented N, NE, E, SE, S, SW, W, NW (verified exact against the supplied
# mu 0.3 raster: 0/349,253,120 cells). Each entry is the movement vector (drow, dcol) for
# that band's edge: band 1 = north (row - 1). NOTE on the earlier 'reversed order' claim:
# that was a slicing-label bug in the agent's brute force; the lead's documented order is
# correct and is what this graph implements.
DIRS = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]
SNAP_RADIUS = 20          # cells (600 m), STONE_RULE.md rule 4
MIN_HAUL = float(os.environ.get("NURAGHE_MIN_HAUL", "15.0"))
# flatm, spec addendum 2 (5 Nov): was 100 (D-016); even on-outcrop sites drag at
# least 15 m. NURAGHE_MIN_HAUL=10 builds the HAUL10 sensitivity variant.


def load_cfg():
    return yaml.safe_load((ROOT / "config.yaml").read_text())


def build_outcrop_grid(lith, dc) -> tuple[np.ndarray, dict[str, int]]:
    """Single uint8 grid: 255 = no outcrop, else 1..n per STONE class (BUILDSTONE=1)."""
    classes = sorted(lith.loc[lith["BUILDSTONE"] == 1, "STONE"].unique())
    codes = {c: i + 1 for i, c in enumerate(classes)}
    shapes = [(geom, codes[st]) for st, geom in zip(lith["STONE"], lith.geometry)
              if st in codes]
    grid = rasterize(shapes, out_shape=(dc.height, dc.width),
                     transform=dc.transform, fill=255, dtype="uint8")
    return grid, codes


def build_graph(bands: np.ndarray, wbands: np.ndarray | None = None):
    """Directed anisotropic graph over `bands`' land mask. The TOPOLOGY (node set =
    cells positive in any band; which directed moves exist = band k > 0 at the source
    cell) always comes from `bands`; edge WEIGHTS come from `wbands` (same shape and
    band order) when given, else from `bands` itself. mode_haul38 passes the mu 0.38
    raster here: identical mu 0.3 topology, but Dijkstra minimises mu 0.38 cost."""
    H, W = bands.shape[1], bands.shape[2]
    land = (bands > 0).any(axis=0)
    wb = bands if wbands is None else wbands
    n = int(land.sum())
    cell_to_node = np.full(H * W, -1, dtype=np.int32)
    cell_to_node[land.ravel()] = np.arange(n, dtype=np.int32)
    node_to_cell = np.flatnonzero(land.ravel()).astype(np.int32)
    g = None
    for k, (dr, dc_) in enumerate(DIRS):
        b = bands[k]
        r0, r1 = max(0, -dr), H - max(0, dr)
        c0, c1 = max(0, -dc_), W - max(0, dc_)
        frm = b[r0:r1, c0:c1]
        rr, cc = np.nonzero(frm > 0)
        rr = rr + r0
        cc = cc + c0
        vr = rr + dr
        vc = cc + dc_
        ok = land[rr, cc] & land[vr, vc]
        u = cell_to_node[rr[ok] * W + cc[ok]]
        v = cell_to_node[vr[ok] * W + vc[ok]]
        w = wb[k][rr[ok], cc[ok]].astype(np.float32)
        gk = csr_matrix((w, (u, v)), shape=(n, n), dtype=np.float32)
        g = gk if g is None else (g + gk)
        del rr, cc, vr, vc, u, v, w, gk
    g.sum_duplicates()
    return g, cell_to_node, node_to_cell


def build_graph38(bands: np.ndarray, wbands: np.ndarray,
                  super_cells: np.ndarray | None = None):
    """Memory-lean builder for the mu 0.38 graph, equivalent to
    build_graph(bands, wbands) plus mode_haul's super-node extension: the edge set
    and weights are identical (topology from `bands`: land = any band > 0, move k out
    of a cell exists iff bands[k] > 0 there and both endpoints are land; weight =
    wbands[k] read at the SOURCE cell), plus, when super_cells is given (RAW flat
    cell ids r*W+c of the class's outcrop cells), a +1 super row (node n) with 0-cost
    edges to every one of those cells that is on the land mask — exactly the g_ext
    mode_dist/mode_pred/mode_haul assemble from build_graph's output.

    build_graph's own path (per-direction g+gk accumulate, post-hoc concatenate for
    the super node, then dijkstra's internal float64 astype of the float32 weights)
    transiently holds two to three copies of the ~170M-edge matrix and peaked at
    ~6 GB RSS; this builder instead writes the final CSR arrays in place via a
    counting sort over the eight direction streams and allocates the weights as
    float64 from the start (which also lets scipy's dijkstra skip its astype copy).
    Returns (g, cell_to_node, node_to_cell): g is a float64 CSR of shape
    (n(+1), n(+1)), indices sorted within rows, byte-identical to the legacy path's
    canonical output (integer uint8 weights are exact in float32 and float64 alike,
    so distances and predecessors are identical too)."""
    H, W = bands.shape[1], bands.shape[2]
    land = (bands > 0).any(axis=0)
    n = int(land.sum())
    cell_to_node = np.full(H * W, -1, dtype=np.int32)
    cell_to_node[land.ravel()] = np.arange(n, dtype=np.int32)
    node_to_cell = np.flatnonzero(land.ravel()).astype(np.int32)
    windows = []
    counts = []
    row_counts = np.zeros(n, dtype=np.int64)
    for k, (dr, dc_) in enumerate(DIRS):
        r0, r1 = max(0, -dr), H - max(0, dr)
        c0, c1 = max(0, -dc_), W - max(0, dc_)
        windows.append((r0, r1, c0, c1, dr, dc_))
        blk = np.zeros((H, W), dtype=bool)   # full grid so flatnonzero -> global flat ids
        blk[r0:r1, c0:c1] = bands[k][r0:r1, c0:c1] > 0
        blk[r0:r1, c0:c1] &= land[r0:r1, c0:c1]
        blk[r0:r1, c0:c1] &= land[r0 + dr:r1 + dr, c0 + dc_:c1 + dc_]
        counts.append(int(blk.sum()))
        pos = np.flatnonzero(blk.ravel())
        del blk
        u = cell_to_node[pos]         # non-decreasing: pos sorted, cell_to_node monotone
        if len(u):
            row_counts += np.bincount(u, minlength=n)
        del u, pos
    src_nodes = None
    if super_cells is not None:
        src_nodes = np.sort(cell_to_node[np.asarray(super_cells, dtype=np.int64)])
        src_nodes = src_nodes[src_nodes >= 0]
    ns = 0 if src_nodes is None else len(src_nodes)
    has_super = src_nodes is not None
    nnz = sum(counts)
    data = np.empty(nnz + ns, dtype=np.float64)
    indices = np.empty(nnz + ns, dtype=np.int32)
    indptr = np.zeros(n + 2, dtype=np.int64)
    np.cumsum(row_counts, out=indptr[1:n + 1])   # indptr[n] == nnz = super row start
    del row_counts
    data[nnz:] = 0.0                  # super edges cost 0
    if has_super:
        if ns:
            indices[nnz:nnz + ns] = src_nodes
        indptr[n + 1] = nnz + ns
    del src_nodes
    cur = indptr[:n].copy()           # per-row write cursor (row START offsets)
    for k, (r0, r1, c0, c1, dr, dc_) in enumerate(windows):
        blk = np.zeros((H, W), dtype=bool)
        blk[r0:r1, c0:c1] = bands[k][r0:r1, c0:c1] > 0
        blk[r0:r1, c0:c1] &= land[r0:r1, c0:c1]
        blk[r0:r1, c0:c1] &= land[r0 + dr:r1 + dr, c0 + dc_:c1 + dc_]
        pos = np.flatnonzero(blk.ravel())
        del blk
        u = cell_to_node[pos]
        if len(u) == 0:               # direction with no valid moves (not the case here)
            del pos, u
            continue
        flat_dst = pos + (dr * W + dc_)
        v = cell_to_node[flat_dst]
        del flat_dst
        w = wbands[k].ravel()[pos].astype(np.float64)
        del pos
        first = np.empty(len(u), dtype=bool)
        first[0] = True
        np.not_equal(u[1:], u[:-1], out=first[1:])
        starts = np.flatnonzero(first)
        del first
        run_len = np.diff(np.append(starts, len(u)))
        rank = np.arange(len(u), dtype=np.int64)
        rank -= np.repeat(starts, run_len)
        del starts, run_len
        slot = cur[u]                 # row's next free slot for this direction's run
        slot += rank
        del rank
        indices[slot] = v
        data[slot] = w
        cur += np.bincount(u, minlength=n)
        del slot, u, v, w
    # every row's cursor must now sit exactly at the next row's start offset
    assert (cur == indptr[1:n + 1]).all(), "build_graph38: counting-sort fill misaligned"
    del land, cur
    m = n + (1 if has_super else 0)
    g = sp.csr_matrix((data, indices, indptr[:m + 1].astype(np.int32)), shape=(m, m))
    g.sort_indices()
    g.sum_duplicates()
    return g, cell_to_node, node_to_cell


def snap_to_valid(cell, valid: np.ndarray, radius=SNAP_RADIUS):
    r, c = cell
    H, W = valid.shape
    best = None
    for rr in range(max(0, r - radius), min(H, r + radius + 1)):
        for cc in range(max(0, c - radius), min(W, c + radius + 1)):
            if valid[rr, cc]:
                d2 = (rr - r) ** 2 + (cc - c) ** 2
                if best is None or d2 < best[0]:
                    best = (d2, (rr, cc))
    return best[1] if best else None


def load_terrain():
    cfg = load_cfg()
    src = cfg["data"]["sources"]
    with rasterio.open((ROOT / src["drag_cost"]["file"]).resolve()) as dc:
        bands = dc.read()
        transform, H, W = dc.transform, dc.height, dc.width
    return cfg, bands, transform, H, W


def needed_classes():
    sets = pd.read_csv(SETS_FILE or Path("../data/inputs/stone/site_stone_sets.csv").resolve())
    return sorted({c.strip() for v in sets["stone_set"] for c in v.split(";")})


def mode_site_nodes():
    cfg, bands, transform, H, W = load_terrain()
    sites = gpd.read_file(ROOT / cfg["data"]["sources"]["sites"]["file"])
    valid = (bands > 0).any(axis=0)
    land = valid
    cell_to_node = np.full(H * W, -1, dtype=np.int32)
    cell_to_node[land.ravel()] = np.arange(int(land.sum()), dtype=np.int32)
    from rasterio.transform import rowcol
    rows = []
    for _, s in sites.iterrows():
        r, c = rowcol(transform, s.geometry.x, s.geometry.y)
        flags = []
        if not (0 <= r < H and 0 <= c < W) or not (bands[:, r, c] > 0).any():
            sn = snap_to_valid((r, c), valid)
            if sn is None:
                rows.append(dict(uid=s["uid"], cell_id=-1, node=-1, flags="unsnapable"))
                continue
            r, c = sn
            flags.append("snapped")
        cell_id = r * W + c
        node = int(cell_to_node[cell_id])
        rows.append(dict(uid=s["uid"], cell_id=cell_id, node=node, flags=";".join(flags)))
    pd.DataFrame(rows).to_csv(CACHE / "site_nodes.csv", index=False)
    print(f"site_nodes: {len(rows)}")


def mode_dist(cls: str):
    cfg, bands, transform, H, W = load_terrain()
    lith = gpd.read_file((ROOT / cfg["data"]["sources"]["lithology"]["file"]).resolve())
    with rasterio.open((ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()) as dc:
        grid, codes = build_outcrop_grid(lith, dc)
    del lith
    gc.collect()
    g, cell_to_node, _ = build_graph(bands)
    del bands
    gc.collect()
    n1 = g.shape[0]
    if cls not in codes:
        print(f"{cls}: no outcrop cells")
        return
    cells = np.flatnonzero(grid.ravel() == codes[cls])
    del grid
    gc.collect()
    src_cells = np.sort(cell_to_node[cells])
    del cells, cell_to_node
    src_cells = src_cells[src_cells >= 0]
    gc.collect()
    if len(src_cells) == 0:
        print(f"{cls}: no outcrop cells")
        return
    nnz = g.nnz
    indptr = np.concatenate([g.indptr, [nnz + len(src_cells)]]).astype(np.int32)
    indices = np.concatenate([g.indices, src_cells]).astype(np.int32)
    data = np.concatenate([g.data, np.zeros(len(src_cells), dtype=np.float32)])
    del g
    gc.collect()
    g_ext = sp.csr_matrix((data, indices, indptr), shape=(n1 + 1, n1 + 1))
    dist = csg.dijkstra(g_ext, directed=True, indices=n1)
    np.save(CACHE / f"dist_{cls.replace('/', '_')}.npy", dist[:-1].astype(np.float32))
    print(f"{cls}: {int(np.isfinite(dist[:-1]).sum()):,} cells reachable of {n1:,}", flush=True)


def mode_winners():
    cfg = load_cfg()
    sites = gpd.read_file(ROOT / cfg["data"]["sources"]["sites"]["file"])
    sets = pd.read_csv(SETS_FILE or Path("../data/inputs/stone/site_stone_sets.csv").resolve()).set_index("UID")
    nodes = pd.read_csv(CACHE / "site_nodes.csv").set_index("uid")
    dists = {}
    for cls in needed_classes():
        f = CACHE / f"dist_{cls.replace('/', '_')}.npy"
        if f.exists():
            dists[cls] = np.load(f, mmap_mode="r")
    rows = []
    for _, s in sites.iterrows():
        node = int(nodes.loc[s["uid"], "node"])
        flags = nodes.loc[s["uid"], "flags"]
        vals = {}
        if node >= 0:
            for cls in [x.strip() for x in sets.loc[s["uid"], "stone_set"].split(";")]:
                d = dists.get(cls)
                if d is not None and node < d.shape[0] and np.isfinite(d[node]):
                    vals[cls] = float(d[node])
        if not vals:
            rows.append(dict(uid=s["uid"], cls="", dist=np.nan, flags=flags))
            continue
        cls = min(vals, key=vals.get)
        rows.append(dict(uid=s["uid"], cls=cls, dist=vals[cls], flags=flags))
    pd.DataFrame(rows).to_csv(CACHE / "winners.csv", index=False)
    w = pd.DataFrame(rows)
    print("winners:", w["cls"].replace("", "UNREACHABLE").value_counts().to_dict())


def mode_pred(cls: str):
    cfg, bands, transform, H, W = load_terrain()
    lith = gpd.read_file((ROOT / cfg["data"]["sources"]["lithology"]["file"]).resolve())
    with rasterio.open((ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()) as dc:
        grid, codes = build_outcrop_grid(lith, dc)
    del lith
    gc.collect()
    winners = pd.read_csv(CACHE / "winners.csv", keep_default_na=False)
    mine = winners[winners["cls"] == cls]
    if mine.empty:
        print(f"{cls}: no winning sites")
        return
    g, cell_to_node, node_to_cell = build_graph(bands)
    del bands
    gc.collect()
    SUPER = g.shape[0]
    if cls not in codes:
        print(f"{cls}: no outcrop cells")
        return
    cells = np.flatnonzero(grid.ravel() == codes[cls])
    del grid
    gc.collect()
    src_cells = np.sort(cell_to_node[cells])
    del cells, cell_to_node
    src_cells = src_cells[src_cells >= 0]
    nnz = g.nnz
    indptr = np.concatenate([g.indptr, [nnz + len(src_cells)]]).astype(np.int32)
    indices = np.concatenate([g.indices, src_cells]).astype(np.int32)
    data = np.concatenate([g.data, np.zeros(len(src_cells), dtype=np.float32)])
    del g
    gc.collect()
    g_ext = sp.csr_matrix((data, indices, indptr), shape=(SUPER + 1, SUPER + 1))
    _, pred = csg.dijkstra(g_ext, directed=True, indices=SUPER, return_predecessors=True)
    del g_ext, data, indices, indptr
    gc.collect()
    nodes = pd.read_csv(CACHE / "site_nodes.csv").set_index("uid")
    rows = []
    for _, w_ in mine.iterrows():
        node = int(nodes.loc[w_["uid"], "node"])
        q = node
        hops = 0
        while pred[q] not in (-9999, SUPER) and hops < 1_000_000:
            q = pred[q]
            hops += 1
        qr, qc = divmod(int(node_to_cell[q]), W)
        qx, qy = transform * (qc + 0.5, qr + 0.5)
        rows.append(dict(uid=w_["uid"], qx=round(qx, 1), qy=round(qy, 1)))
    pd.DataFrame(rows).to_csv(CACHE / f"quarry_{cls.replace('/', '_')}.csv", index=False)
    print(f"{cls}: quarry cells for {len(rows)} sites")


def mode_haul(cls: str):
    """Pred walk per site; re-price the walked path at mu 0.38 and mu 0.1 (same moves,
    per parameters_headline.yaml kbest_route_note). Rails rule: dry route > 1,000 m real
    -> the mu 0.1 column is the site's pricing; else the 0.38 column."""
    cfg, bands, transform, H, W = load_terrain()
    lith = gpd.read_file((ROOT / cfg["data"]["sources"]["lithology"]["file"]).resolve())
    with rasterio.open((ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()) as dc:
        grid, codes = build_outcrop_grid(lith, dc)
    del lith
    gc.collect()
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu038_25832_int.tif").resolve()) as r38:
        mu38 = r38.read()
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu01_25832_int.tif").resolve()) as r01:
        mu01 = r01.read()
    winners = pd.read_csv(CACHE / "winners.csv", keep_default_na=False)
    mine = winners[winners["cls"] == cls]
    if mine.empty:
        print(f"{cls}: no winning sites")
        return
    g, cell_to_node, node_to_cell = build_graph(bands)
    SUPER = g.shape[0]
    if cls not in codes:
        print(f"{cls}: no outcrop cells")
        return
    cells = np.flatnonzero(grid.ravel() == codes[cls])
    del grid
    gc.collect()
    src_cells = np.sort(cell_to_node[cells])
    del cells, cell_to_node
    src_cells = src_cells[src_cells >= 0]
    nnz = g.nnz
    indptr = np.concatenate([g.indptr, [nnz + len(src_cells)]]).astype(np.int32)
    indices = np.concatenate([g.indices, src_cells]).astype(np.int32)
    data = np.concatenate([g.data, np.zeros(len(src_cells), dtype=np.float32)])
    del g
    gc.collect()
    g_ext = sp.csr_matrix((data, indices, indptr), shape=(SUPER + 1, SUPER + 1))
    _, pred = csg.dijkstra(g_ext, directed=True, indices=SUPER, return_predecessors=True)
    del g_ext, data, indices, indptr, bands
    gc.collect()
    nodes = pd.read_csv(CACHE / "site_nodes.csv").set_index("uid")
    rows = []
    for _, w_ in mine.iterrows():
        node = int(nodes.loc[w_["uid"], "node"])
        q = node
        path = [q]
        hops = 0
        while pred[q] not in (-9999, SUPER) and hops < 1_000_000:
            q = pred[q]
            path.append(q)
            hops += 1
        qr, qc = divmod(int(node_to_cell[q]), W)
        qx, qy = transform * (qc + 0.5, qr + 0.5)
        # repricing: the haul route is DIRECTED quarry -> site. The pred walk yields
        # [site, ..., quarry], so the real edges run path[i+1] -> path[i]; each edge's
        # cost is read at the quarry-side cell (the source of the move).
        C30 = float(w_["dist"])
        C38 = C01 = L = 0.0
        if len(path) > 1:
            cells_seq = node_to_cell[np.array(path, dtype=np.int64)]  # [site..quarry]
            rr = cells_seq // W
            cc = cells_seq % W
            # reversed: u = path[i+1] (quarry side), v = path[i] (site side)
            ur = rr[1:]; uc = cc[1:]
            vr = rr[:-1]; vc = cc[:-1]
            dr = vr - ur
            dc = vc - uc
            dstep = np.where((np.abs(dr) + np.abs(dc)) == 2,
                             np.float32(30.0) * np.float32(np.sqrt(np.float32(2.0))),
                             np.float32(30.0))
            L = float(dstep.sum())
            from sourcing import DIRS as BAND_DIRS
            dir_index = {(d[0], d[1]): i for i, d in enumerate(BAND_DIRS)}
            kk = np.array([dir_index[(int(a), int(b))] for a, b in zip(dr, dc)])
            ucells = (ur * W + uc).astype(np.int64)
            C38 = float(mu38[kk, ucells // W, ucells % W].sum())
            C01 = float(mu01[kk, ucells // W, ucells % W].sum())
        rows.append(dict(uid=w_["uid"], qx=round(qx, 1), qy=round(qy, 1),
                         C30=round(C30, 1), C38=round(C38, 1), C01=round(C01, 1),
                         L_real_m=round(L, 1)))
    pd.DataFrame(rows).to_csv(CACHE / f"quarry_{cls.replace('/', '_')}.csv", index=False)
    print(f"{cls}: haul rows for {len(rows)} sites (C30/C38/C01/L)", flush=True)


def mode_haul38(cls: str):
    """mu 0.38 (dry-ground) routing variant of mode_haul. Same machinery — terrain
    bands, outcrop grid, super source over the class's outcrop cells, Dijkstra with
    predecessors — but the graph edge weights are the mu 0.38 drag cost read at each
    move's source cell (build_graph38(bands, mu38, super_cells=...): identical
    topology, same dir_index over DIRS convention as mode_haul's re-pricing, cost =
    mu38[band, source_row, source_col]), so the walked route is the site's CHEAPEST
    MU 0.38 haul, whose
    winning outcrop may differ from the mu 0.3 winner (that is the point: L_real_m is
    the mu 0.3 route's length, which is the wrong quantity for the >1,000 m rails
    rule). Per winning site this records uid, L38 (geometric metres of the route, same
    dstep formula as L_real_m), C38w (mu 0.38 cost sum of that route), qx38/qy38
    (winning quarry cell centre, same transform) -> cache/haul38_{cls}.csv.
    Assembly into data/used/haul_len38.csv is mode_haul38_assemble()."""
    cfg, bands, transform, H, W = load_terrain()
    lith = gpd.read_file((ROOT / cfg["data"]["sources"]["lithology"]["file"]).resolve())
    with rasterio.open((ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()) as dc:
        grid, codes = build_outcrop_grid(lith, dc)
    del lith
    gc.collect()
    with rasterio.open((ROOT / "../data/inputs/costsurface_mu/sardinia_drag_cost_8dir_mu038_25832_int.tif").resolve()) as r38:
        mu38 = r38.read()
    winners = pd.read_csv(CACHE / "winners.csv", keep_default_na=False)
    mine = winners[winners["cls"] == cls]
    if mine.empty:
        print(f"{cls} (haul38): no winning sites")
        return
    if cls not in codes:
        print(f"{cls} (haul38): no outcrop cells")
        return
    cells = np.flatnonzero(grid.ravel() == codes[cls])
    del grid
    gc.collect()
    g, cell_to_node, node_to_cell = build_graph38(bands, mu38, super_cells=cells)
    del bands, cells, cell_to_node
    gc.collect()  # mu38 stays alive for the C38w re-price below
    SUPER = g.shape[0] - 1
    dist38, pred = csg.dijkstra(g, directed=True, indices=SUPER,
                                return_predecessors=True)
    del g
    gc.collect()
    if not np.isfinite(dist38[:-1]).any():
        print(f"{cls} (haul38): no land outcrop cells for the super source")
        return
    nodes = pd.read_csv(CACHE / "site_nodes.csv").set_index("uid")
    dir_index = {(d[0], d[1]): i for i, d in enumerate(DIRS)}
    rows = []
    bad = 0
    for _, w_ in mine.iterrows():
        node = int(nodes.loc[w_["uid"], "node"])
        q = node
        path = [q]
        hops = 0
        while pred[q] not in (-9999, SUPER) and hops < 1_000_000:
            q = pred[q]
            path.append(q)
            hops += 1
        qr, qc = divmod(int(node_to_cell[q]), W)
        qx, qy = transform * (qc + 0.5, qr + 0.5)
        # same walk geometry as mode_haul: the haul route is DIRECTED quarry -> site,
        # the pred walk yields [site..quarry], so real edges run path[i+1] -> path[i]
        # and each edge's mu 0.38 cost is read at the quarry-side (source) cell.
        C38w = L = 0.0
        if len(path) > 1:
            cells_seq = node_to_cell[np.array(path, dtype=np.int64)]  # [site..quarry]
            rr = cells_seq // W
            cc = cells_seq % W
            ur = rr[1:]; uc = cc[1:]   # u = path[i+1] (quarry side)
            vr = rr[:-1]; vc = cc[:-1]  # v = path[i] (site side)
            dr = vr - ur
            dcc = vc - uc
            dstep = np.where((np.abs(dr) + np.abs(dcc)) == 2,
                             np.float32(30.0) * np.float32(np.sqrt(np.float32(2.0))),
                             np.float32(30.0))
            L = float(dstep.sum())
            kk = np.array([dir_index[(int(a), int(b))] for a, b in zip(dr, dcc)])
            ucells = (ur * W + uc).astype(np.int64)
            C38w = float(mu38[kk, ucells // W, ucells % W].sum())
        # invariant: the walked path must realise the Dijkstra optimum on the mu 0.38
        # surface (reachability is identical to mu 0.3: same topology, weights > 0)
        d_opt = float(dist38[node])
        if not np.isfinite(d_opt) or abs(C38w - d_opt) > 1e-2 * max(1.0, d_opt):
            bad += 1
            print(f"WARNING haul38 {w_['uid']}: C38w {C38w} != dijkstra {d_opt}")
        rows.append(dict(uid=w_["uid"], L38=round(L, 1), C38w=round(C38w, 1),
                         qx38=round(qx, 1), qy38=round(qy, 1)))
    del dist38, pred, mu38
    gc.collect()
    pd.DataFrame(rows).to_csv(CACHE / f"haul38_{cls.replace('/', '_')}.csv", index=False)
    print(f"{cls} (haul38): {len(rows)} sites, L38/C38w/qx38/qy38, "
          f"{bad} optimum mismatches", flush=True)


def mode_haul38_all():
    """Driver: run mode_haul38 for every stone class, each in its own subprocess
    (same memory-isolation design as the dist/pred/haul pipeline: the container is
    cgroup-capped — 10 GiB here — and each class's Dijkstra must exit before the
    next). Skips classes whose cache/haul38_{cls}.csv already exists, so an
    interrupted run resumes; delete those files to force a rebuild."""
    import subprocess
    import sys
    classes = needed_classes()
    print(f"haul38-all: {len(classes)} classes: {classes}", flush=True)
    for cls in classes:
        out = CACHE / f"haul38_{cls.replace('/', '_')}.csv"
        if out.exists() and out.stat().st_size > 0:
            print(f"haul38-all: {cls} already done ({out.name}), skipping", flush=True)
            continue
        print(f"haul38-all: === {cls} ===", flush=True)
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                            "haul38", "--class", cls], cwd=str(ROOT))
        if r.returncode != 0:
            print(f"haul38-all: {cls} FAILED rc={r.returncode}, stopping", flush=True)
            raise SystemExit(r.returncode)


def mode_haul38_assemble():
    """Assemble cache/haul38_*.csv into data/used/haul_len38.csv (uid,L38,C38w,qx38,
    qy38), one row per site, sorted by uid, same site universe as haul_tables.csv
    (winners.csv). Sites with no mu 0.38 route keep a NaN row and are reported."""
    parts = [pd.read_csv(f) for f in sorted(CACHE.glob("haul38_*.csv"))]
    if not parts:
        raise SystemExit("haul38 assemble: no cache/haul38_*.csv inputs found")
    out = pd.concat(parts, ignore_index=True)
    if out["uid"].duplicated().any():
        dup = out.loc[out["uid"].duplicated(), "uid"].tolist()
        raise SystemExit(f"haul38 assemble: duplicate uids across class files: {dup}")
    winners = pd.read_csv(CACHE / "winners.csv", keep_default_na=False)
    missing = sorted(set(winners["uid"]) - set(out["uid"]))
    if missing:
        print(f"haul38 assemble: {len(missing)} site(s) with no mu 0.38 route: {missing}")
        out = pd.concat([out, pd.DataFrame(dict(uid=missing))], ignore_index=True)
    extra = sorted(set(out["uid"]) - set(winners["uid"]))
    if extra:
        raise SystemExit(f"haul38 assemble: uids not in winners.csv: {extra}")
    out = out.sort_values("uid", kind="mergesort").reset_index(drop=True)
    out_path = ROOT / "data/used/haul_len38.csv"
    out.to_csv(out_path, index=False)
    print(f"haul38 assemble: {len(out)} rows -> {out_path}")


def mode_assemble():
    out_name = os.environ.get("NURAGHE_ASSEMBLE_OUT", "data/used/sourcing.csv")
    winners = pd.read_csv(CACHE / "winners.csv", keep_default_na=False)
    quarry = {}
    for f in CACHE.glob("quarry_*.csv"):
        q = pd.read_csv(f)
        for _, r_ in q.iterrows():
            quarry[r_["uid"]] = (r_["qx"], r_["qy"])
    out = []
    for _, w_ in winners.iterrows():
        uid = w_["uid"]
        if not w_["cls"]:
            out.append(dict(uid=uid, haul_flatm=MIN_HAUL, stone_class="local_quarry",
                            quarry_x_25832=None, quarry_y_25832=None, flags=w_["flags"]))
            continue
        d = float(w_["dist"])
        haul = max(d, MIN_HAUL)
        flags = w_["flags"]
        if d < MIN_HAUL:
            flags = flags + ";min_haul_floor" if flags else "min_haul_floor"
        qx, qy = quarry.get(uid, (None, None))
        out.append(dict(uid=uid, haul_flatm=round(haul, 1), stone_class=w_["cls"],
                        quarry_x_25832=qx, quarry_y_25832=qy, flags=flags))
    out = pd.DataFrame(out)
    out_path = Path(out_name)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out.to_csv(out_path, index=False)
    summary = out.groupby("stone_class")["haul_flatm"].agg(["count", "mean", "min", "max"]).round(1)
    txt = (f"sites: {len(out)}\nflags: {out['flags'].value_counts().to_dict()}\n{summary.to_string()}\n")
    (ROOT / "data/used/sourcing_summary.txt").write_text(txt)
    print(txt)


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["site-nodes", "dist", "winners", "pred", "haul",
                                     "assemble", "haul38", "haul38-all", "haul38-assemble"])
    ap.add_argument("--class", dest="cls")
    a = ap.parse_args()
    if a.mode == "site-nodes":
        mode_site_nodes()
    elif a.mode == "dist":
        mode_dist(a.cls)
    elif a.mode == "winners":
        mode_winners()
    elif a.mode == "pred":
        mode_pred(a.cls)
    elif a.mode == "haul":
        mode_haul(a.cls)
    elif a.mode == "assemble":
        mode_assemble()
    elif a.mode == "haul38":
        mode_haul38(a.cls)
    elif a.mode == "haul38-all":
        mode_haul38_all()
    elif a.mode == "haul38-assemble":
        mode_haul38_assemble()


if __name__ == "__main__":
    main()
