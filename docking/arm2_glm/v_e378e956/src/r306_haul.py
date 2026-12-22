#!/usr/bin/env python3
"""R306: haul tables for the 7-stone rule (stone.stone_rule=stones7).

Every site may quarry any of the 7 permitted classes (recorded stone not used):
limestone/marble, metamorphic, basalt, granite, acid volcanic, trachyte, andesite.
Reuses the cached per-class mu 0.3 distance fields where present; runs the reverse
dijkstra haul search per winning class exactly as src/haul_reference.py.
Output: data/used/haul_tables_stones7.csv (same columns as haul_tables.csv).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
import yaml
from scipy.sparse import csr_matrix
import scipy.sparse as sp
import scipy.sparse.csgraph as csg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from haul_reference import outcrop_grid
PERMITTED = ["limestone/marble", "metamorphic", "basalt", "granite",
             "acid volcanic", "trachyte", "andesite"]
CACHE = ROOT / "data/used/cache"


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    sites = gpd.read_file(ROOT / cfg["data"]["sources"]["sites"]["file"])
    sets = pd.read_csv(Path("../data/inputs/stone/site_stone_sets.csv").resolve())
    sets["stone_set"] = "; ".join(PERMITTED)          # stones7: same set for every site
    sets["Q_SRC"] = "fallback"
    lith = gpd.read_file(Path(cfg["data"]["sources"]["lithology"]["file"]).resolve())
    with rasterio.open((ROOT / cfg["data"]["sources"]["drag_cost"]["file"]).resolve()) as dc:
        bands = dc.read()
        transform, H, W = dc.transform, dc.height, dc.width
        grid, codes = outcrop_grid(lith, dc)
    from sourcing import build_graph, snap_to_valid, MIN_HAUL, DIRS
    cell_to_node = None
    node_to_cell = None
    g = None
    n = None
    valid = (bands > 0).any(axis=0)
    classes = [c for c in PERMITTED if c in codes]

    def build_g():
        gg, c2n, n2c = build_graph(bands)
        return gg, c2n, n2c
    print(f"classes: {classes}", flush=True)

    # pass 1: winners per site over the 7-class set
    dists = {}
    for cls in classes:
        g, cell_to_node, node_to_cell = build_g()
        n = g.shape[0]
        cells = np.flatnonzero(grid.ravel() == codes[cls])
        src_cells = np.sort(cell_to_node[cells])
        src_cells = src_cells[src_cells >= 0]
        if len(src_cells) == 0:
            continue
        nnz = g.nnz
        indptr = np.concatenate([g.indptr, [nnz + len(src_cells)]]).astype(np.int32)
        indices = np.concatenate([g.indices, src_cells]).astype(np.int32)
        data = np.concatenate([g.data, np.zeros(len(src_cells), dtype=np.float32)])
        g_ext = sp.csr_matrix((data, indices, indptr), shape=(n + 1, n + 1))
        del g  # free the base graph; g_ext contains it
        import gc; gc.collect()
        d = csg.dijkstra(g_ext, directed=True, indices=n)
        dists[cls] = d[:-1].astype(np.float32)
        del g_ext, d
        import gc; gc.collect()
        print(f"  {cls}: reachable {np.isfinite(dists[cls]).sum():,}", flush=True)

    rows = []
    winners = []
    from rasterio.transform import rowcol
    for _, s in sites.iterrows():
        r, c = rowcol(transform, s.geometry.x, s.geometry.y)
        flags = []
        if not (0 <= r < H and 0 <= c < W) or not (bands[:, r, c] > 0).any():
            sn = snap_to_valid((r, c), valid)
            if sn is None:
                rows.append(dict(uid=s["uid"], haul_flatm=MIN_HAUL, stone_class="local_quarry",
                                 qx=None, qy=None, flags="unsnapable"))
                continue
            r, c = sn
            flags.append("snapped")
        node = int(cell_to_node[r * W + c])
        vals = {}
        if node >= 0:
            for cls in classes:
                d = dists.get(cls)
                if d is not None and np.isfinite(d[node]):
                    vals[cls] = float(d[node])
        if not vals:
            rows.append(dict(uid=s["uid"], haul_flatm=MIN_HAUL, stone_class="local_quarry",
                             qx=None, qy=None, flags=";".join(flags + ["unreachable"])))
            continue
        cls = min(vals, key=vals.get)
        haul = max(vals[cls], MIN_HAUL)
        if vals[cls] < MIN_HAUL:
            flags.append("min_haul_floor")
        rows.append(dict(uid=s["uid"], haul_flatm=round(haul, 1), stone_class=cls,
                         qx=None, qy=None, flags=";".join(flags)))
        winners.append((s["uid"], cls, node, vals[cls]))
    del dists
    import gc; gc.collect()

    # pass 2: quarry cell per winner class (reverse dijkstra with predecessors)
    SUPER = n
    quarry = {}
    g, cell_to_node, node_to_cell = build_g()
    SUPER = g.shape[0]
    for cls in sorted({c for _, c, _, _ in winners}):
        cells = np.flatnonzero(grid.ravel() == codes[cls])
        nodes = np.sort(cell_to_node[cells])
        nodes = nodes[nodes >= 0]
        nnz = g.nnz
        indptr = np.concatenate([g.indptr, [nnz + len(nodes)]]).astype(np.int32)
        indices = np.concatenate([g.indices, nodes]).astype(np.int32)
        data = np.concatenate([g.data, np.zeros(len(nodes), dtype=np.float32)])
        g_ext = sp.csr_matrix((data, indices, indptr), shape=(SUPER + 1, SUPER + 1))
        del g
        gc.collect()
        _, pred = csg.dijkstra(g_ext, directed=True, indices=SUPER, return_predecessors=True)
        del g_ext, data, indices, indptr
        gc.collect()
        for uid, c_, node, _d in winners:
            if c_ != cls:
                continue
            q = node
            hops = 0
            while pred[q] not in (-9999, SUPER) and hops < 1_000_000:
                q = pred[q]
                hops += 1
            qr, qc = divmod(int(node_to_cell[q]), W)
            qx, qy = transform * (qc + 0.5, qr + 0.5)
            quarry[uid] = (round(qx, 1), round(qy, 1))
        del pred
        gc.collect()
        print(f"  quarry cells {cls}: done", flush=True)

    out = []
    for uid, haul, cls, qxy, flags in [
            (r["uid"], r["haul_flatm"], r["stone_class"], None, r["flags"]) for r in rows]:
        qx, qy = quarry.get(uid, (None, None))
        out.append(dict(uid=uid, haul_flatm=haul, stone_class=cls, qx=qx, qy=qy, flags=flags))
    pd.DataFrame(out).to_csv(ROOT / "data/used/haul_tables_stones7.csv", index=False)
    print(f"R306 haul tables (stones7): {len(out)} rows -> data/used/haul_tables_stones7.csv")


if __name__ == "__main__":
    main()
