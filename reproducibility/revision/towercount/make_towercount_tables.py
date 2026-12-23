"""Tower-count sensitivity: build one prepared-table cache per tower-count variant. The model code is not changed.

The model reads TWR_N only from the prepared haul tables: <cache>/sites_haul.csv (code/model.py load_haul),
<cache>/haul/sites_haul_mu0.38.csv and _mu0.1.csv (code/lit.py mixed_haul) and <cache>/sea/sites_haul_sea2kn.csv
(code/sea.py load_haul). Every table with a TWR_N column is copied with only that field rewritten (text level, all
other bytes untouched); every other entry of the base cache is linked, and each variant cache gets its own empty runs/.

Imputed sites = TWR_FILL == 1 in the sites shapefile (the record gives no tower count; TWR_N there is the assumed
minimum: 1, or 2 for a site recorded as a complex).
  A  baseline: TWR_N unchanged (the copied tables must be byte-identical to the base cache; checked below).
  B  every imputed site +1 tower.
  C  every imputed site: a count drawn from the empirical distribution of RECORDED counts (TWR_FILL == 0) of the same
     site TYPE, restricted to counts >= the site's assumed minimum. TYPEs with fewer than MIN_REC recorded counts (type
     unknown: 'Nuraghe non classificato', 'Nuraghe scomparso') draw from all recorded sites. One draw,
     numpy default_rng(DRAW_SEED), imputed sites in shapefile order; the same draw for every seed and scenario.
Writes <caches>/config_full_audited_tc{A,B,C}/ and <caches>/towers_by_variant.csv (UID, TYPE, TWR_FILL, A, B, C).
Run: python -B make_towercount_tables.py <sites shapefile> <base cache: outputs/caches/config_full_audited> <outputs/caches>
"""
import os, sys, filecmp
import numpy as np
import pandas as pd
import pyogrio

SHP, SRC, CACHES = sys.argv[1], sys.argv[2], sys.argv[3]
DRAW_SEED = 20261223
MIN_REC = 30

t = pyogrio.read_dataframe(SHP, read_geometry=False, columns=["UID", "TYPE", "TWR_N", "TWR_FILL"])
imp = t.TWR_FILL.to_numpy() == 1
print(f"sites {len(t)}; imputed (TWR_FILL==1) {imp.sum()} = {100 * imp.mean():.1f}%; recorded {(~imp).sum()}")
print("imputed by TYPE x assumed TWR_N:\n", pd.crosstab(t.TYPE[imp], t.TWR_N[imp]).to_string())

A = t.TWR_N.to_numpy().astype(int)
B = A + imp.astype(int)
rec = t[~imp]
rng = np.random.default_rng(DRAW_SEED)
C = A.copy()
pools = {}
for i in np.flatnonzero(imp):
    ty, mn = t.TYPE.iat[i], A[i]
    own = (rec.TYPE == ty).sum() >= MIN_REC
    base = rec[rec.TYPE == ty] if own else rec
    key = (ty if own else "ALL recorded", int(mn))
    if key not in pools:
        pools[key] = np.sort(base.TWR_N.to_numpy()[base.TWR_N.to_numpy() >= mn].astype(int))
    C[i] = int(rng.choice(pools[key]))
print(f"\nC draw: numpy default_rng({DRAW_SEED}).choice per imputed site in shapefile order")
for k, p in pools.items():
    v, c = np.unique(p, return_counts=True)
    print(f"  pool {k}: n={p.size}, recorded counts {dict(zip(v.tolist(), c.tolist()))}")
var = pd.DataFrame({"UID": t.UID, "TYPE": t.TYPE, "TWR_FILL": t.TWR_FILL, "A": A, "B": B, "C": C})
os.makedirs(CACHES, exist_ok=True)
var.to_csv(os.path.join(CACHES, "towers_by_variant.csv"), index=False)
for v in "ABC":
    x = var[v].to_numpy()
    print(f"\n{v}: total towers {x.sum()}; imputed sites by TYPE x {v}:\n" + pd.crosstab(var.TYPE[imp], x[imp]).to_string())

oldmap = dict(zip(t.UID, A))


def rewrite(src, dst, newmap):
    """Copy src -> dst replacing only the TWR_N field (text level). Checks the old TWR_N equals the shapefile's."""
    with open(src, newline="") as fh:
        lines = fh.read().split("\n")
    hdr = lines[0].split(",")
    j = hdr.index("TWR_N"); u = hdr.index("UID")
    assert u < j and '"' not in lines[0]
    out = [lines[0]]; n = 0; nchg = 0
    for ln in lines[1:]:
        if ln == "":
            out.append(ln); continue
        f = ln.split(",", j + 1)                    # fields up to TWR_N carry no quotes or commas (checked)
        assert '"' not in ",".join(f[:j + 1]), src
        uid = f[u]
        assert int(f[j]) == oldmap[uid], (src, uid)
        nv = str(newmap[uid]); nchg += nv != f[j]; f[j] = nv
        out.append(",".join(f)); n += 1
    with open(dst, "w", newline="") as fh:
        fh.write("\n".join(out))
    return n, nchg


for v in "ABC":
    newmap = dict(zip(t.UID, var[v]))
    cd = os.path.join(CACHES, f"config_full_audited_tc{v}")
    os.makedirs(os.path.join(cd, "runs"))
    for name in sorted(os.listdir(SRC)):
        p = os.path.join(SRC, name)
        if name == "runs":
            continue
        if name in ("haul", "sea"):
            os.makedirs(os.path.join(cd, name))
            for fn in sorted(os.listdir(p)):
                q = os.path.join(p, fn)
                if fn.startswith("sites_haul") and fn.endswith(".csv"):
                    n, k = rewrite(os.path.realpath(q), os.path.join(cd, name, fn), newmap)
                    print(f"[{v}] rewrote {name}/{fn}: {n} rows, {k} TWR_N changed")
                else:
                    os.symlink(os.path.realpath(q), os.path.join(cd, name, fn))
        elif name == "sites_haul.csv":
            n, k = rewrite(os.path.realpath(p), os.path.join(cd, name), newmap)
            print(f"[{v}] rewrote {name}: {n} rows, {k} TWR_N changed")
        else:
            os.symlink(os.path.realpath(p), os.path.join(cd, name))
cdA = os.path.join(CACHES, "config_full_audited_tcA")
for rel in ["sites_haul.csv"] + [f"{d}/{f}" for d in ("haul", "sea") for f in os.listdir(os.path.join(cdA, d))
                                 if f.startswith("sites_haul") and f.endswith(".csv")]:
    same = filecmp.cmp(os.path.join(cdA, rel), os.path.realpath(os.path.join(SRC, rel)), shallow=False)
    print(f"[A] {rel} byte-identical to the base cache: {same}")
    assert same
print("done")
