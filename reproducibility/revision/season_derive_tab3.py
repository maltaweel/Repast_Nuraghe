"""Derive island_seasons across season lengths for the engine-A MR rows (article Table 6) from their 90-day
per-site outputs, with the cohort reconstruction validated on MR_P10 in season_rescale_check.py (outcome: Appendix S2).
Self-check: the reconstruction at s=90 must reproduce each scenario's own island_seasons for every seed.
VALID ONLY IF the scenario has no season-indexed logic (no rolling/demographic starts, levy, food cap, maintenance,
masons); for MR_P20 / MR_P100 / MR_alone_P10 / MR_handover_P10 this is read from the code and checked in direct runs
at 40 and 120 days by b_check.py.
Run: python -B season_derive_tab3.py <OUT dir> <scenario> [seasons...]
"""
import sys, os
import pandas as pd

OUT, SCEN = sys.argv[1], sys.argv[2]
SEAS = [int(x) for x in sys.argv[3:]] or [40, 45, 50, 55, 60, 65, 70, 75, 80, 90, 100, 105, 110, 120]
d = pd.read_csv(os.path.join(OUT, SCEN, "nuraghe_manhours_runs.csv.gz"),
                usecols=["seed", "UID", "start_season", "finish_season", "days"])
isl = pd.read_csv(os.path.join(OUT, SCEN, "island_by_seed.csv")).set_index("seed")
d["start_day"] = (d.start_season - 1) * 90
d["finish_day"] = d.start_day + d.days - 1
assert ((d.finish_day // 90 + 1) == d.finish_season).all(), "day convention fails at s=90"
D = {seed: [int(h.days.max()) for _, h in sorted(g.groupby("start_season"))] for seed, g in d.groupby("seed")}
# cohort starts must sit exactly at a season tick after the previous cohort's last finish (phased, no waits)
gaps = []
for seed, g in d.groupby("seed"):
    st = sorted(g.start_season.unique())
    for a, b in zip(st, st[1:]):
        fa = g[g.start_season == a].finish_season.max()
        gaps.append(b - fa)
print(f"{SCEN}: seeds {len(D)}, cohorts/seed {sorted({len(v) for v in D.values()})}, "
      f"next-cohort start - previous last finish season: {sorted(set(gaps))}")


def predict(Dk, s):
    start = 0
    for dk in Dk:
        F = start + dk - 1
        start = s * (F // s + 1)
    return F // s + 1, F


self90 = [predict(D[k], 90)[0] == int(isl.loc[k, "island_seasons"]) for k in sorted(D)]
print(f"self-check s=90: {sum(self90)}/{len(self90)} seeds exact")
print("s\tmean_island_seasons\tmin\tmax\tle500\tmean_(F+1)/s\tmax_(F+1)/s_min_seed")
for s in SEAS:
    P = [predict(D[k], s) for k in sorted(D)]
    y = [p for p, _ in P]; f = [(F + 1) / s for _, F in P]
    print(f"{s}\t{sum(y)/len(y):.2f}\t{min(y)}\t{max(y)}\t{sum(v <= 500 for v in y)}\t{sum(f)/len(f):.2f}\t{min(f):.2f}")
