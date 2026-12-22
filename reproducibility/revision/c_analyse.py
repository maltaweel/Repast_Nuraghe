"""Extra-seed analysis: seeds 1-100 (reported 90-day outputs, OUT) + new seeds 101-N (queue_revision.tsv rows rev_*_x,
code/, 90 d). Season rescale = exact season_derive_tab3.py replay (cohort working-day durations D_k from the 90-d per-site
outputs; next cohort at s*(floor(F_k/s)+1); island years = (F_last+1)/s; within 500 y <=> island_seasons <= 500).
Grade: the grading rule of the article as submitted (builders below 300,000 for all MR rows): ruled out = 0 within
500 y and fastest > 750 y; less likely = share < 50%; consistent = share >= 95%; open = rest. The thresholds are
unchanged in the revision, which names the categories operationally: ruled out = none within 750 y, less likely =
under half, open = half to 95%, consistent = 95% or more (Section 5.3; extra_seed_categories.py).
Run: python -B c_analyse.py <OUT dir> <RUN dir> MOST_REALISTIC_P10=rev_mr_x MOST_REALISTIC_P20=rev_p20_x \
       MOST_REALISTIC_alone_P10=rev_alone_x MOST_REALISTIC_handover_P10=rev_handover_x > c_analyse_output.txt
"""
import sys, os, math
import pandas as pd

OUT, RUN = sys.argv[1], sys.argv[2]
MAP = dict(a.split("=") for a in sys.argv[3:])
SEAS = [40, 45, 50, 55, 60, 65, 70, 75, 80, 90, 100, 105, 110, 120]
COLS = ["seed", "UID", "start_season", "finish_season", "days"]


def cohorts(path):
    d = pd.read_csv(path, usecols=COLS)
    d["start_day"] = (d.start_season - 1) * 90
    d["finish_day"] = d.start_day + d.days - 1
    assert ((d.finish_day // 90 + 1) == d.finish_season).all()
    gaps = set()
    for seed, g in d.groupby("seed"):
        st = sorted(g.start_season.unique())
        for a, b in zip(st, st[1:]):
            gaps.add(int(b - g[g.start_season == a].finish_season.max()))
    return {int(k): [int(h.days.max()) for _, h in sorted(g.groupby("start_season"))] for k, g in d.groupby("seed")}, gaps


def predict(Dk, s):
    start = 0
    for dk in Dk:
        F = start + dk - 1
        start = s * (F // s + 1)
    return F // s + 1, F


def wilson(k, n, z=1.959964):
    p = k / n; den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return 100 * (c - h), 100 * (c + h)


def grade(k, n, fastest):
    if k == 0 and fastest > 750: return "ruled out"
    if k / n < 0.5: return "less likely"
    if k / n >= 0.95: return "consistent"
    return "open"


for scen, tag in MAP.items():
    Dold, g1 = cohorts(os.path.join(OUT, scen, "nuraghe_manhours_runs.csv.gz"))
    newdir = os.path.join(RUN, "outputs", tag, "scenarios_alliance", scen)
    Dnew, g2 = cohorts(os.path.join(newdir, "nuraghe_manhours_runs.csv.gz"))
    isl = pd.read_csv(os.path.join(newdir, "island_by_seed.csv")).set_index("seed")
    assert not set(Dold) & set(Dnew)
    assert sorted(Dold) == list(range(1, 101))
    self90 = sum(predict(Dnew[k], 90)[0] == int(isl.loc[k, "island_seasons"]) for k in Dnew)
    nN = len(Dnew); lo, hi = min(Dnew), max(Dnew)
    print(f"\n## {scen}: old seeds {min(Dold)}-{max(Dold)} ({len(Dold)}, OUT), new seeds {lo}-{hi} ({nN}, {newdir}); "
          f"cohorts/seed new {sorted({len(v) for v in Dnew.values()})}; next-cohort gap seasons old {sorted(g1)} new {sorted(g2)}; "
          f"new self-check s=90 island_seasons {self90}/{nN} exact")
    sets = {"1-100": Dold, f"{lo}-{hi}": Dnew, f"1-{hi}": {**Dold, **Dnew}}
    print("s\tset\tn\tmean_y\twithin500\tshare%\tWilson95%\tfastest_y(seed)\tslowest_y(seed)\tgrade")
    for s in SEAS:
        for nm, D in sets.items():
            P = {k: predict(D[k], s) for k in D}
            y = {k: (F + 1) / s for k, (_, F) in P.items()}
            kk = sum(isea <= 500 for isea, _ in P.values()); n = len(P)
            assert kk == sum(v <= 500 for v in y.values())
            fk = min(y, key=y.get); sk = max(y, key=y.get)
            wl, wh = wilson(kk, n)
            print(f"{s}\t{nm}\t{n}\t{sum(y.values())/n:.2f}\t{kk}\t{100*kk/n:.1f}\t{wl:.1f}-{wh:.1f}\t"
                  f"{y[fk]:.2f}({fk})\t{y[sk]:.2f}({sk})\t{grade(kk, n, y[fk])}")
