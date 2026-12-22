#!/usr/bin/env python3
"""Face-0 identity gate for the k-best table (D-031): every site's face 0 in
data/used/haul_kbest.csv must equal the passed data/used/haul_tables.csv row exactly
(C30, C38, C01, L_real_m, winner face cell). Exit non-zero on any mismatch."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    kb = pd.read_csv(ROOT / "data/used/haul_kbest.csv")
    f0 = kb[kb["k"] == 0].set_index("uid")
    ht = pd.read_csv(ROOT / "data/used/haul_tables.csv").set_index("uid")
    common = ht.index.intersection(f0.index)
    missing = set(ht.index) - set(f0.index)
    bad = []
    for uid in common:
        a, b = f0.loc[uid], ht.loc[uid]
        if not (abs(a["C30"] - b["C30"]) < 1e-9 and abs(a["C38"] - b["C38"]) < 1e-9
                and abs(a["C01"] - b["C01"]) < 1e-9
                and abs(a["L_real_m"] - b["L_real_m"]) < 1e-6
                and int(a["face_cell"]) == int(b["winner_face_cell"])):
            bad.append(uid)
    print(f"kbest sites: {len(f0)} | passed-table sites: {len(ht)} | missing: {len(missing)}"
          f" | face-0 mismatches: {len(bad)}")
    if bad:
        print("first mismatches:", bad[:5])
        for uid in bad[:3]:
            print("  kbest:", f0.loc[uid][["C30", "C38", "C01", "L_real_m", "face_cell"]].to_dict())
            print("  passed:", ht.loc[uid][["C30", "C38", "C01", "L_real_m", "winner_face_cell"]].to_dict())
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
