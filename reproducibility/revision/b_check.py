"""Check runs: direct runs at s=40/120, seeds 1-8, vs the season_derive_tab3.py replay from the 90-day outputs.
Per seed: predicted island_seasons and (F+1)/s from the 90-d cohort durations (exact RD logic) vs the new run's
island_by_seed.csv and its own per-site last finish day; also per-site 'days' and mh_total vs the 90-d output.
OUT: scenario output folders of the reported 90-day runs (code/, config/queue.tsv); RUN: the run folder of
reproducibility/revision/queue_revision.tsv (rows rev_*_s40 / rev_*_s120 write RUN/outputs/<tag>/).
Run: python -B b_check.py <OUT dir> <RUN dir>
"""
import sys, os
import pandas as pd

OUT, RUN = sys.argv[1], sys.argv[2]
ROWS = [("MOST_REALISTIC_P20", "rev_p20"), ("MOST_REALISTIC_P100", "rev_p100"),
        ("MOST_REALISTIC_alone_P10", "rev_alone"), ("MOST_REALISTIC_handover_P10", "rev_handover")]
COLS = ["seed", "UID", "mh_total", "start_season", "finish_season", "days"]


def predict(Dk, s):
    start = 0
    for dk in Dk:
        F = start + dk - 1
        start = s * (F // s + 1)
    return F // s + 1, F


print("scenario\ts\tseeds\tisland_seasons_exact\tF_exact\tsite_days_equal_90d\tsite_mh_equal_90d\t"
      "mean_pred_(F+1)/s\tmean_new_(F+1)/s\tper-seed new island_seasons")
allok = True
for scen, tag in ROWS:
    ref = pd.read_csv(os.path.join(OUT, scen, "nuraghe_manhours_runs.csv.gz"), usecols=COLS)
    ref = ref[ref.seed <= 8].sort_values(["seed", "UID"]).reset_index(drop=True)
    D = {k: [int(h.days.max()) for _, h in sorted(g.groupby("start_season"))] for k, g in ref.groupby("seed")}
    for s in (40, 120):
        d0 = os.path.join(RUN, "outputs", f"{tag}_s{s}", "scenarios_alliance", scen)
        new = pd.read_csv(os.path.join(d0, "nuraghe_manhours_runs.csv.gz"), usecols=COLS)
        new = new.sort_values(["seed", "UID"]).reset_index(drop=True)
        isl = pd.read_csv(os.path.join(d0, "island_by_seed.csv")).set_index("seed")
        new["finish_day"] = (new.start_season - 1) * s + new.days - 1
        assert ((new.finish_day // s + 1) == new.finish_season).all()
        Fnew = new.groupby("seed").finish_day.max()
        seeds = sorted(isl.index)
        ok_is = sum(predict(D[k], s)[0] == int(isl.loc[k, "island_seasons"]) for k in seeds)
        ok_F = sum(predict(D[k], s)[1] == int(Fnew.loc[k]) for k in seeds)
        same_days = len(new) == len(ref) and bool((new.UID.values == ref.UID.values).all()
                                                  and (new.days.values == ref.days.values).all())
        same_mh = same_days and bool(((new.mh_total - ref.mh_total).abs()
                                      <= 1e-6 * ref.mh_total.abs().clip(lower=1)).all())
        mp = sum((predict(D[k], s)[1] + 1) / s for k in seeds) / len(seeds)
        mn = sum((Fnew.loc[k] + 1) / s for k in seeds) / len(seeds)
        allok &= ok_is == len(seeds) == 8 and ok_F == 8
        print(f"{scen}\t{s}\t{len(seeds)}\t{ok_is}/{len(seeds)}\t{ok_F}/{len(seeds)}\t{same_days}\t{same_mh}\t"
              f"{mp:.2f}\t{mn:.2f}\t{','.join(str(int(isl.loc[k, 'island_seasons'])) for k in seeds)}")
print("ALL EXACT" if allok else "NOT ALL EXACT")
