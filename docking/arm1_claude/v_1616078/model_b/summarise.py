"""Engine B run summaries (section 22): per seed island days and island MH; per site mean/min/max over seeds.

.venv/bin/python -m model_b.summarise RUN_DIR
Writes RUN_DIR/summary_b.csv (one row per seed), summary_b.json (mean, sd, min, max, n of the island columns) and
aggregate_b_sites.csv (per UID mean/min/max of every numeric site column over seeds).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ISLAND_COLS = ("island_days", "island_mh", "island_mh_transport", "island_mh_other", "island_mh_idle",
               "island_mh_help", "island_stone_kg", "n_helpers_total", "n_splits_total")


def summarise(run):
    run = Path(run)
    rows = []
    for f in sorted(run.glob("seed_*/island_b.json")):
        j = json.loads(f.read_text())
        rows.append({k: j.get(k) for k in ("seed", "finished", "n_sites", "n_finished", *ISLAND_COLS)})
    if not rows:
        raise FileNotFoundError(f"no seed_*/island_b.json in {run}")
    df = pd.DataFrame(rows).sort_values("seed")
    df.to_csv(run / "summary_b.csv", index=False)
    s = {}
    for c in ISLAND_COLS:
        x = pd.to_numeric(df[c], errors="coerce")
        s[c] = {"mean": float(x.mean()), "sd": float(x.std(ddof=1)) if x.count() > 1 else 0.0,
                "min": float(x.min()), "max": float(x.max()), "n": int(x.count())}
    s["_seeds"] = df["seed"].tolist()
    s["_all_finished"] = bool(df["finished"].all())
    s["island_days_rule"] = json.loads(next(run.glob("seed_*/island_b.json")).read_text())["island_days_rule"]
    (run / "summary_b.json").write_text(json.dumps(s, indent=1))
    sites = pd.concat([pd.read_csv(f) for f in sorted(run.glob("seed_*/sites_b.csv"))], ignore_index=True)
    num = [c for c in sites.columns if c not in ("seed", "UID", "TWR_N", "run_signature")]
    g = sites.groupby("UID", sort=True)
    agg = g[num].agg(["mean", "min", "max"])
    agg.columns = [f"{c}_{k}" for c, k in agg.columns]
    out = g[["TWR_N"]].first().join(agg).reset_index()
    out.insert(1, "n_seeds", g.size().values)
    out.to_csv(run / "aggregate_b_sites.csv", index=False)
    return s, df


if __name__ == "__main__":
    s, _ = summarise(sys.argv[1])
    print(json.dumps({k: v for k, v in s.items() if k in ("island_days", "island_mh", "_all_finished")}))
