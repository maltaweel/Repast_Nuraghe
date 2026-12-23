"""Tower-count sensitivity: summary per scenario row x variant (A, B, C of make_towercount_tables.py), paired by seed
with variant A, plus the identity check of A against the reported run of the same scenario.
Years = (F+1)/90 with F = the last finish day (start_day = (start_season-1)*90, F = start_day + days - 1), as in the
article's tables. Within the window <=> island_seasons <= 500. Category: the grading rule of the article (as in
c_analyse.py; largest cohort >= 300,000 builders -> less likely (builders); else ruled out = none within 500 y and the
fastest seed > 750 y; less likely = under half; consistent = 95% or more; open = the rest).
Rows are <row>=<scenario>[:<reported scenario>]; run folders are outputs/tc_<V>_<row>/ (queue_towercount.tsv). A row
without an A run (the ceiling-off rows, nc) is paired with the reported run of <reported scenario>.
Run: python -B analyse_towercount.py <OUT dir> <RUN dir> p10=MOST_REALISTIC_P10 p20=MOST_REALISTIC_P20 \
       p100=MOST_REALISTIC_P100 alone=MOST_REALISTIC_alone_P10 handover=MOST_REALISTIC_handover_P10 \
       nc=MOST_REALISTIC_noceil_P10:MOST_REALISTIC_P10 > analyse_towercount_output.txt
"""
import sys, os
import numpy as np
import pandas as pd

OUT, RUN = sys.argv[1], sys.argv[2]
ROWS = dict(a.split("=") for a in sys.argv[3:])
S = 90
COLS = ["seed", "UID", "TWR_N", "mh_total", "mh_received", "builders", "start_season", "finish_season", "days", "tonnes"]


def grade(k, n, fastest, peak):
    if peak >= 300000: return "less likely (builders)"
    if k == 0 and fastest > 750: return "ruled out"
    if k / n < 0.5: return "less likely"
    if k / n >= 0.95: return "consistent"
    return "open"


def per_seed(d):
    d = pd.read_csv(os.path.join(d, "nuraghe_manhours_runs.csv.gz"), usecols=COLS)
    d["F"] = (d.start_season - 1) * S + d.days - 1
    assert ((d.F // S + 1) == d.finish_season).all()
    g = d.groupby("seed")
    r = pd.DataFrame({"years": (g.F.max() + 1) / S, "mh": g.mh_total.sum(), "recv": g.mh_received.sum(),
                      "towers": g.TWR_N.sum(), "tonnes": g.tonnes.sum(),
                      "peak": d.groupby(["seed", "start_season"]).builders.sum().groupby("seed").max()})
    return r, d


rows_out = []
for row, scen in ROWS.items():
    scen, _, refscen = scen.partition(":")         # row=SCEN[:REFSCEN] (REFSCEN = reported baseline, default SCEN)
    ref_dir = os.path.join(OUT, refscen or scen)
    ref, _ = per_seed(ref_dir)
    ref_isl = pd.read_csv(os.path.join(ref_dir, "island_by_seed.csv")).set_index("seed")
    base = None
    if not os.path.exists(os.path.join(RUN, "outputs", f"tc_A_{row}")):
        base = ref                                   # no A run for this row: pair with the reported run
        print(f"[{row}] no A run: paired with the reported {ref_dir}")
    for v in "ABC":
        d = os.path.join(RUN, "outputs", f"tc_{v}_{row}", "scenarios_alliance", scen)
        if not os.path.exists(os.path.join(d, "island_by_seed.csv")):
            print(f"[{row} {v}] missing: {d}"); continue
        r, raw = per_seed(d)
        isl = pd.read_csv(os.path.join(d, "island_by_seed.csv")).set_index("seed")
        assert sorted(r.index) == list(range(1, 101)) and sorted(isl.index) == list(range(1, 101)), "seeds 1-100"
        assert (r.years.index == isl.index.sort_values()).all()
        k = int((isl.island_seasons <= 500).sum())
        assert k == int((r.years <= 500).sum())                     # same rule on both bases (integer days)
        if v == "A":
            base = r
            same_isl = isl.sort_index().equals(ref_isl.sort_index())
            rd = pd.read_csv(os.path.join(ref_dir, "nuraghe_manhours_runs.csv.gz")).sort_values(["seed", "UID"]).reset_index(drop=True)
            nd = pd.read_csv(os.path.join(d, "nuraghe_manhours_runs.csv.gz")).sort_values(["seed", "UID"]).reset_index(drop=True)
            same_runs = rd.equals(nd)
            print(f"IDENTITY {row} A vs reported {ref_dir}: island_by_seed.csv equal {same_isl}; "
                  f"nuraghe_manhours_runs (all columns, all seeds/sites) equal {same_runs}; "
                  f"mean years A {r.years.mean():.2f} vs reported {ref.years.mean():.2f}")
        pair = ""
        if base is not None:
            j = r.join(base, rsuffix="_A", how="inner")
            assert len(j) == 100, f"n_paired {len(j)}"
            dy = j.years - j.years_A
            pair = (f"n_paired {len(j)}; dyears mean {dy.mean():+.2f} sd {dy.std(ddof=1):.2f} min {dy.min():+.2f} max {dy.max():+.2f}; "
                    f"slower {int((dy > 0).sum())} faster {int((dy < 0).sum())} equal {int((dy == 0).sum())}; "
                    f"dMH mean {(j.mh - j.mh_A).mean() / 1e6:+.2f} M")
        fk = r.years.idxmin()
        res = dict(row=row, scenario=scen, variant=v, towers=int(r.towers.iloc[0]), tonnes_M=r.tonnes.mean() / 1e6,
                   years_mean=r.years.mean(), years_sd=r.years.std(ddof=1), fastest=r.years.min(), fastest_seed=int(fk),
                   slowest=r.years.max(), within500=k, mh_M=r.mh.mean() / 1e6, mh_sd_M=r.mh.std(ddof=1) / 1e6,
                   help_share=raw.mh_received.sum() / raw.mh_total.sum(), peak_builders=r.peak.mean(),
                   grade=grade(k, 100, r.years.min(), r.peak.mean()), paired_vs_A=pair)
        assert r.towers.nunique() == 1
        rows_out.append(res)
        print(f"[{row} {v}] towers {res['towers']}; years {res['years_mean']:.2f} (sd {res['years_sd']:.2f}; fastest "
              f"{res['fastest']:.2f} seed {fk}; slowest {res['slowest']:.2f}); within500 {k}/100; MH {res['mh_M']:.1f} M "
              f"(sd {res['mh_sd_M']:.2f}); help share {res['help_share']:.4f}; largest cohort {res['peak_builders']:.0f}; "
              f"grade {res['grade']}; {pair}")
    print(f"[{row} reported] years {ref.years.mean():.2f}; within500 {int((ref_isl.island_seasons <= 500).sum())}; MH {ref.mh.mean() / 1e6:.1f} M")
pd.DataFrame(rows_out).to_csv(os.path.join(RUN, "outputs", "towercount_summary_table.csv"), index=False, float_format="%.4f")
