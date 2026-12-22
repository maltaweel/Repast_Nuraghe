"""Supervisor check file for a face table (D045) and comparison with an earlier table.

Writes <out_csv> (one row per site x face: UID, face_rank 0-4, face_id, source_class, src_x, src_y, C03, C038,
C01, L_m), <out_csv>.sha256, and, with --compare, <out_csv minus .csv>_vs_<tag>.json: per site whether the land
face set, the order and the rank-0 face equal the earlier table's (land rows, ordered by its face_rank).

  .venv/bin/python scripts/faces_check.py data/processed/site_faces.parquet data/processed/faces_check_v3.csv \
      --compare data/processed/site_faces_v2_trip_ranked.parquet --tag v2
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

COLS = ["UID", "face_rank", "face_id", "source_class", "src_x", "src_y", "C03", "C038", "C01", "L_m"]


def check_csv(faces, out_csv):
    df = pd.read_parquet(faces)
    df = df[df["mode"] == "land"].sort_values(["UID", "face_rank"])[COLS]
    df.to_csv(out_csv, index=False, float_format="%.3f", lineterminator="\n")
    h = hashlib.sha256(Path(out_csv).read_bytes()).hexdigest()
    Path(str(out_csv) + ".sha256").write_text(f"{h}  {Path(out_csv).name}\n")
    return h, len(df)


def compare(new, old):
    def seq(p):
        d = pd.read_parquet(p, columns=["UID", "mode", "face_id", "face_rank"])
        d = d[d["mode"] == "land"].sort_values(["UID", "face_rank"])
        return d.groupby("UID")["face_id"].apply(tuple)
    j = pd.concat([seq(new).rename("new"), seq(old).rename("old")], axis=1)
    assert j.notna().all().all(), "site sets differ"
    same_set = [set(a) == set(b) for a, b in zip(j["new"], j["old"])]
    same_order = [a == b for a, b in zip(j["new"], j["old"])]
    same_r0 = [a[0] == b[0] for a, b in zip(j["new"], j["old"])]
    n_common = [len(set(a) & set(b)) for a, b in zip(j["new"], j["old"])]
    return {"n_sites": int(len(j)), "same_land_face_set": int(sum(same_set)),
            "same_ordered_land_faces": int(sum(same_order)), "same_rank0_land_face": int(sum(same_r0)),
            "different_set": int(len(j) - sum(same_set)),
            "same_set_different_order": int(sum(s and not o for s, o in zip(same_set, same_order))),
            "different_rank0": int(len(j) - sum(same_r0)),
            "faces_in_common_histogram": {str(k): int(v) for k, v in
                                          pd.Series(n_common).value_counts().sort_index().items()},
            "different_rank0_uids": sorted(u for u, s in zip(j.index, same_r0) if not s)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("faces")
    ap.add_argument("out_csv")
    ap.add_argument("--compare")
    ap.add_argument("--tag", default="old")
    a = ap.parse_args()
    h, n = check_csv(a.faces, a.out_csv)
    print(f"{a.out_csv}: {n} rows, sha256 {h}")
    if a.compare:
        rep = compare(a.faces, a.compare)
        rep.update(new=str(a.faces), old=str(a.compare))
        out = Path(a.out_csv).with_name(Path(a.out_csv).stem + f"_vs_{a.tag}.json")
        out.write_text(json.dumps(rep, indent=1))
        print(json.dumps({k: v for k, v in rep.items() if k != "different_rank0_uids"}, indent=1))
        print("different rank0:", rep["different_rank0_uids"][:20])


if __name__ == "__main__":
    main()
