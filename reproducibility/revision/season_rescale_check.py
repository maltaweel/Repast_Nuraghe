"""Season-length rescale check for MR_P10 (read-only over OUT nuraghe_manhours_runs.csv.gz).

Question: does season length s only regroup the same working-day schedule into seasons?
If yes, the per-site working-day spans ('days') and man-hours are identical across s for each seed,
and island_seasons at any s follows exactly from the per-cohort working-day durations D_k:
  cohort 0 starts on day 0; cohort k ends on day F_k = start_k + D_k - 1 (D_k = longest site span);
  the next cohort starts at the next season tick: start_{k+1} = s * (floor(F_k / s) + 1)
  (alliance.py season_step: a cohort starts only when all current towers are done, at the season tick);
  island_seasons = floor(F_last / s) + 1.
OUT: folder holding the scenario output folders (scenarios_alliance/<scenario>/) of the queue entries named in RUNS
(config/queue.tsv: MOST_REALISTIC_P10 and MOST_REALISTIC_ALT_season<s>_P10).
Run: python -B season_rescale_check.py <OUT dir> [extra seasons...]
"""
import sys, os, math
import pandas as pd

OUT = sys.argv[1]
EXTRA = [int(x) for x in sys.argv[2:]]
RUNS = {40: "MOST_REALISTIC_ALT_season40_P10", 45: "MOST_REALISTIC_ALT_season45_P10",
        75: "MOST_REALISTIC_ALT_season75_P10", 80: "MOST_REALISTIC_ALT_season80_P10",
        90: "MOST_REALISTIC_P10", 120: "MOST_REALISTIC_ALT_season120_P10",
        220: "MOST_REALISTIC_ALT_season220_P10", 290: "MOST_REALISTIC_ALT_season290_P10",
        328: "MOST_REALISTIC_ALT_season328_P10"}
COLS = ["seed", "UID", "mh_total", "start_season", "finish_season", "days"]


def load(s):
    d = pd.read_csv(os.path.join(OUT, RUNS[s], "nuraghe_manhours_runs.csv.gz"), usecols=COLS)
    d["start_day"] = (d.start_season - 1) * s
    d["finish_day"] = d.start_day + d.days - 1
    return d.sort_values(["seed", "UID"]).reset_index(drop=True)


def cohorts(d):
    """per seed: list of (cohort start_season, D_k, frozenset of UIDs), ordered by start."""
    out = {}
    for seed, g in d.groupby("seed"):
        lst = []
        for ss, h in g.groupby("start_season"):
            lst.append((ss, int(h.days.max()), frozenset(h.UID)))
        out[seed] = sorted(lst)
    return out


def predict(D, s):
    start = 0
    for dk in D:
        F = start + dk - 1
        start = s * (F // s + 1)
    return F // s + 1, F


ref = load(90)
refc = cohorts(ref)
isl_ref = pd.read_csv(os.path.join(OUT, RUNS[90], "island_by_seed.csv")).set_index("seed")
print(f"reference s=90 ({RUNS[90]}): {ref.seed.nunique()} seeds, {len(ref)} site rows, "
      f"cohorts per seed {sorted({len(v) for v in refc.values()})}")
print("s\tseeds\tsite_days_equal\tsite_mh_equal\tcohort_sets_equal\tconv_ok\tpred_island_seasons_exact\t"
      "max_abs_err\tmean_actual\tmean_pred\tmean_(F+1)/s\tle500_actual\tle500_pred")
for s in sorted(RUNS):
    d = load(s)
    isl = pd.read_csv(os.path.join(OUT, RUNS[s], "island_by_seed.csv")).set_index("seed")
    same_days = bool((d.days.values == ref.days.values).all() and (d.UID.values == ref.UID.values).all())
    same_mh = bool(((d.mh_total - ref.mh_total).abs() <= 1e-6 * ref.mh_total.abs().clip(lower=1)).all())
    conv = bool(((d.finish_day // s + 1) == d.finish_season).all())
    c = cohorts(d)
    sets_eq = all([x[2] for x in c[k]] == [x[2] for x in refc[k]] for k in refc)
    errs, preds, fs = [], [], []
    for seed in sorted(refc):
        p, F = predict([x[1] for x in refc[seed]], s)
        preds.append(p); fs.append((F + 1) / s)
        errs.append(p - int(isl.loc[seed, "island_seasons"]))
    act = isl.loc[sorted(refc), "island_seasons"].astype(int).tolist()
    print(f"{s}\t{len(act)}\t{same_days}\t{same_mh}\t{sets_eq}\t{conv}\t"
          f"{sum(e == 0 for e in errs)}/{len(errs)}\t{max(abs(e) for e in errs)}\t"
          f"{sum(act)/len(act):.2f}\t{sum(preds)/len(preds):.2f}\t{sum(fs)/len(fs):.2f}\t"
          f"{sum(a <= 500 for a in act)}\t{sum(p <= 500 for p in preds)}")

if EXTRA:
    print("\nderived (no run) from s=90 cohort durations: s\tmean_island_seasons\tmedian\tmin\tmax\tle500\tmean_(F+1)/s")
    for s in EXTRA:
        P = [predict([x[1] for x in refc[seed]], s) for seed in sorted(refc)]
        y = sorted(p for p, _ in P)
        n = len(y)
        med = (y[n // 2 - 1] + y[n // 2]) / 2
        print(f"{s}\t{sum(y)/n:.2f}\t{med:.1f}\t{y[0]}\t{y[-1]}\t{sum(v <= 500 for v in y)}\t"
              f"{sum((F + 1) / s for _, F in P)/n:.2f}")
