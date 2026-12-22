#!/bin/bash
# Engine B haul tables + NID0417100 patch. Runs ALONE: waits for any live mpirun.
cd "$(dirname "$0")/.."
PY=.venv/bin/python
while [ "$(ps aux | grep -E 'prterun|batch_engine|batch_runner' | grep -v grep | wc -l)" -gt 0 ]; do sleep 15; done
echo "machine free at $(date +%H:%M:%S); building"
MU=../data/inputs/costsurface_mu
EX=../data/inputs/extra

for spec in "mu01|$MU/sardinia_drag_cost_8dir_mu01_25832_int.tif|" \
            "mu038|$MU/sardinia_drag_cost_8dir_mu038_25832_int.tif|" \
            "mu005|$EX/sardinia_drag_cost_8dir_mu005_25832_int.tif|" \
            "mu05|$EX/sardinia_drag_cost_8dir_mu05_25832_int.tif|" \
            "buildstone||ALL" \
            "buildstone_mu01|$MU/sardinia_drag_cost_8dir_mu01_25832_int.tif|ALL"; do
  name="${spec%%|*}"; rest="${spec#*|}"
  raster="${rest%%|*}"; codes="${rest#*|}"
  env NURAGHE_KFACES=1 ${raster:+NURAGHE_RASTER=$raster} ${codes:+NURAGHE_CODES=$codes} \
    NURAGHE_KBEST_OUT=data/used/haul_$name.csv NURAGHE_KBEST_PATHS=data/used/haul_$name.npz \
    $PY src/build_kbest.py > /tmp/b_$name.log 2>&1 && echo "$name done $(date +%H:%M:%S)" \
    || { echo "$name FAILED"; tail -3 /tmp/b_$name.log; }
done

NURAGHE_KFACES=1 NURAGHE_COMPLEXFAR=1 \
  NURAGHE_KBEST_OUT=/tmp/haul_complexfar_raw.csv NURAGHE_KBEST_PATHS=/tmp/haul_complexfar_raw.npz \
  $PY src/build_kbest.py > /tmp/b_cfar.log 2>&1 && echo "complexfar raw done $(date +%H:%M:%S)"

$PY - <<'PYEOF'
import pandas as pd, geopandas as gpd
ROOT = "."
far0 = pd.read_csv("/tmp/haul_complexfar_raw.csv").query("k == 0").set_index("uid")
base0 = pd.read_csv(f"{ROOT}/data/used/haul_kbest.csv").query("k == 0").set_index("uid")
tw = gpd.read_file(f"{ROOT}/data/used/sites.gpkg").set_index("uid")["towers"]
rows = []
for uid, src in far0.iterrows():
    if int(tw.get(uid, 1)) < 3:
        src = base0.loc[uid]
    rows.append(dict(uid=uid, k=0, region=src["region"], face_cell=src["face_cell"],
                     C30=src["C30"], C38=src["C38"], C01=src["C01"],
                     L_real_m=src["L_real_m"], qx=src["qx"], qy=src["qy"],
                     path_len=src["path_len"]))
pd.DataFrame(rows).to_csv(f"{ROOT}/data/used/haul_complexfar.csv", index=False)
n_far = sum(1 for uid in far0.index if int(tw.get(uid, 1)) >= 3)
print(f"complexfar merged: {len(rows)} rows, {n_far} far (T>=3)")
PYEOF
echo "complexfar merged $(date +%H:%M:%S)"

NURAGHE_ONLY=NID0417100 NURAGHE_KFACES=5 \
  NURAGHE_KBEST_OUT=/tmp/kbest_nid0417100.csv NURAGHE_KBEST_PATHS=/tmp/kbest_nid0417100.npz \
  $PY src/build_kbest.py > /tmp/b_nid.log 2>&1 && echo "nid0417100 rebuilt $(date +%H:%M:%S)"

$PY - <<'PYEOF'
import pandas as pd, numpy as np
ROOT = "."
new = pd.read_csv("/tmp/kbest_nid0417100.csv")
print("new faces for NID0417100:", len(new))
print(new[["k", "region", "C30", "C38", "C01", "L_real_m"]].to_string(index=False))
kb = pd.read_csv(f"{ROOT}/data/used/haul_kbest.csv")
old = kb.index[kb["uid"] == "NID0417100"]
f0_new = new[new["k"] == 0].iloc[0]
f0_old = kb.loc[old[0]]
same = all(abs(float(a) - float(b)) < 1e-9 for a, b in
           zip(f0_new[["C30", "C38", "C01", "L_real_m"]], f0_old[["C30", "C38", "C01", "L_real_m"]])) \
       and int(f0_new["face_cell"]) == int(f0_old["face_cell"])
assert same, "face 0 changed!"
first = old[0]
after = kb.loc[first:].drop(index=old)
out = pd.concat([kb.iloc[:first], new[kb.columns], after], ignore_index=True)
out.to_csv(f"{ROOT}/data/used/haul_kbest.csv", index=False)
z = dict(np.load(f"{ROOT}/data/used/haul_paths.npz"))
zn = np.load("/tmp/kbest_nid0417100.npz")
for key in zn.files:
    if key.endswith("::NID0417100"):
        z[key] = zn[key]
np.savez(f"{ROOT}/data/used/haul_paths.npz", allow_pickle=False, **z)
print(f"merged in place (pos {first}): rows {len(out)}, face0 identical: {same}")
PYEOF
echo "nid0417100 merged $(date +%H:%M:%S)"

$PY src/check_kbest.py && echo "gate PASS" || echo "gate FAIL"
$PY - <<'PYEOF'
import hashlib
for f in ("haul_kbest.csv", "haul_paths.npz", "haul_mu01.csv", "haul_mu038.csv",
          "haul_mu005.csv", "haul_mu05.csv", "haul_buildstone.csv",
          "haul_buildstone_mu01.csv", "haul_complexfar.csv"):
    h = hashlib.sha256(open(f"data/used/{f}", "rb").read()).hexdigest()
    print(f, h[:16])
PYEOF
echo "ALL DONE $(date +%H:%M:%S)"
