"""Summarise a scenario run directory (results/<v>/<scenario>/seed_*/) across seeds.

Writes <run>/summary_island.csv (one row per seed) and <run>/summary.json (mean, sd, min, max, n).
Usage: .venv/bin/python scripts/summarise_run.py results/v2/headline_P10
"""
import json
import sys
from pathlib import Path

import pandas as pd


def main(run_dir):
    run = Path(run_dir)
    rows = []
    for d in sorted(run.glob("seed_*")):
        f = d / "island.json"
        if not f.exists():
            continue
        j = json.loads(f.read_text())
        r = {"seed": int(d.name.split("_")[1]),
             "finished": j.get("finished"),
             "pct_nuraghi_finished": j.get("pct_nuraghi_finished"),
             "pct_nuraghi_in_simulation": j.get("pct_nuraghi_in_simulation"),
             "calendar_years_to_finish_all": j.get("calendar_years_to_finish_all"),
             "mean_years_per_nuraghe": j.get("mean_years_per_nuraghe"),
             "builders_total": j.get("builders_total"),
             "max_active_cohort_residents": j.get("max_active_cohort_residents"),
             "mh_by_helpers": j.get("mh_by_helpers"),
             "n_help_events": j.get("n_help_events"),
             "n_alliances": j.get("n_alliances"),
             # ADD-4 L5 / S1 / S3 (engine A island.json)
             "island_years_p95": j.get("island_years_p95"),
             "relay_share_chosen": j.get("relay_share_chosen"),
             "relay_share_made": j.get("relay_share_made"),
             "ceiling_binding": j.get("ceiling_binding")}
        stages = j.get("mh_by_stage", {})
        for k, v in stages.items():
            r[f"mh_{k}"] = v
        r["mh_total"] = sum(stages.values())
        fu = d / "face_use.csv"
        if fu.exists():
            u = pd.read_csv(fu)
            r["towers_by_sea"] = int((u["mode"] == "sea").sum())
            r["sites_using_sea"] = int(u.loc[u["mode"] == "sea", "UID"].nunique())
        rows.append(r)
    df = pd.DataFrame(rows).sort_values("seed")
    df.to_csv(run / "summary_island.csv", index=False)
    num = df.drop(columns=["seed"]).select_dtypes("number")
    s = {c: {"mean": float(num[c].mean()), "sd": float(num[c].std(ddof=1)) if len(num) > 1 else 0.0,
             "min": float(num[c].min()), "max": float(num[c].max()), "n": int(num[c].count())} for c in num}
    s["_seeds"] = df["seed"].tolist()
    s["_all_finished"] = bool(df["finished"].all()) if "finished" in df else None
    (run / "summary.json").write_text(json.dumps(s, indent=1))
    print(f"{len(df)} seeds summarised -> {run/'summary_island.csv'}")


if __name__ == "__main__":
    main(sys.argv[1])
