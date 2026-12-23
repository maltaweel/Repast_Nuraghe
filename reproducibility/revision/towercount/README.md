# Tower-count sensitivity (revision)

The Nurnet record gives no tower count for part of the sites (`TWR_FILL = 1` in `data/nurnet/nurnet_nuraghi.shp`).
For these sites the model assumes the minimum: one tower, or two for a site recorded as a complex (`TYPE` =
`Nuraghe complesso`). Tower count sets both the stone of a site and its work party (residents by tower count,
`mr_work_party` in the configuration), so its effect on completion time is not one-directional a priori. This folder
holds the runs that test it. Model results are not published in this repository; the outputs go into the archived
results package.

## Design

- **Lever: input only.** The model reads `TWR_N` only from the prepared haul tables of its cache:
  `sites_haul.csv` (`code/model.py`, `load_haul`), `haul/sites_haul_mu0.38.csv` and `haul/sites_haul_mu0.1.csv`
  (`code/lit.py`, `mixed_haul`) and `sea/sites_haul_sea2kn.csv` (`code/sea.py`, `load_haul`).
  `make_towercount_tables.py` builds one cache per variant in which every `sites_haul*.csv` is a copy with only the
  `TWR_N` field rewritten; every other entry links the base cache. `code/` is unchanged.
- **Variants** (imputed sites only; recorded counts are never changed):

  | Variant | Tower count of an imputed site |
  |---|---|
  | A | the assumed minimum (baseline; its tables are byte-identical to the base cache) |
  | B | the assumed minimum plus one |
  | C | drawn from the recorded counts (`TWR_FILL = 0`) of sites of the same `TYPE`, restricted to counts at or above the site's minimum; `TYPE`s with fewer than 30 recorded counts (type unknown: `Nuraghe non classificato`, `Nuraghe scomparso`) draw from all recorded sites. One draw, `numpy.random.default_rng(20261223)`, imputed sites in shapefile order, the same for every seed and scenario. |

- **Scenarios:** the engine-A rows of the article's main table (MR_P10, MR_P20, MR_P100, MR_alone_P10,
  MR_handover_P10), seeds 1-100, 90-day seasons, for each variant. The engine-B rows (R, Webster) are categorised by
  builders at once, which more towers can only raise; they are not rerun.
- **Population ceiling.** MOST_REALISTIC caps the residents of all communities at the island ceiling
  (`population_ceiling`, `_population_ceiling` in `code/alliance.py`). The scenario `MOST_REALISTIC_noceil` (defined in
  the three configurations here: MOST_REALISTIC with `population_ceiling: 0`, i.e. off) separates the stone and
  work-party effects of the tower count for MR_P10 (rows `tc_B_nc`, `tc_C_nc`). Row `tc_A_nc8` checks that at the
  baseline counts the ceiling-off scenario gives the same part files as MR_P10 (seeds 1-8).
- **Run identity.** Each variant has its own cache, so each run has its own run signature (the signature hashes the
  `TWR_N` column). Variant A has the signature of the reported run of the same scenario and must reproduce it file by
  file (`identity_parts.py`, `analyse_towercount.py`).

## Code version

Model code `code/` as at commit `440e66d` (the version submitted), unchanged: every file of `code/` matches
`CODE_SHA256SUMS` (`cd code && sha256sum -c ../CODE_SHA256SUMS`). The configurations here are
`config/scenarios/config_full_audited.yaml` with only `cache_dir` changed and the one added scenario above.
SHA-256 of the files in this folder: `reproducibility/SHA256SUMS`.

## Files

| File | What |
|---|---|
| `make_towercount_tables.py` | builds `outputs/caches/config_full_audited_tc{A,B,C}/` and `towers_by_variant.csv` (UID, TYPE, TWR_FILL and the count of each variant); prints the draw pools |
| `configs/config_full_audited_tc{A,B,C}.yaml` | one configuration per variant (its cache) |
| `queue_towercount.tsv` | the runs, in the format of `config/queue.tsv` (`est_s`: measured wall time at 8 ranks) |
| `run_towercount.sh` | prepares the configurations and tables in a run folder and runs the queue with `code/run_queue.sh` |
| `identity_parts.py` | part-file identity check (variant A against the reported run; `tc_A_nc8` against `tc_A_p10`) |
| `analyse_towercount.py` | per scenario and variant: island years, runs within the 500-year window, category, island man-hours, share of help received, largest cohort; differences paired by seed with variant A |

## Commands

The run folder is laid out as in the main README ("Run the queue"), with the base cache
`outputs/caches/config_full_audited/` filled (including its sea tables).

```
RUN=/path/to/run; REPO=/path/to/Repast_Nuraghe; DATA=/path/to/data; PYTHON=/path/to/python
RUN=$RUN REPO=$REPO DATA=$DATA PYTHON=$PYTHON bash $REPO/reproducibility/revision/towercount/run_towercount.sh
```

`code/run_queue.sh` reads `$RUN/queue.tsv`; `run_towercount.sh` stops rather than overwrite another queue there, so
use a separate run folder (with the same layout) or move the other queue aside.

Checks and post-processing. `OUT` is the folder holding the reported scenario folders (`scenarios_alliance/`) of
`config/queue.tsv`; `REF` the parts folder of the reported MR_P10 run (`outputs/caches/config_full_audited/runs/`).

```
T=$REPO/reproducibility/revision/towercount
$PYTHON -B $T/identity_parts.py $RUN/outputs/tc_A_p10/parts/alliance_MOST_REALISTIC_P10 $REF/alliance_MOST_REALISTIC_P10
$PYTHON -B $T/identity_parts.py $RUN/outputs/tc_A_nc8/parts/alliance_MOST_REALISTIC_noceil_P10 \
  $RUN/outputs/tc_A_p10/parts/alliance_MOST_REALISTIC_P10 --any-signature
$PYTHON -B $T/analyse_towercount.py $OUT $RUN p10=MOST_REALISTIC_P10 p20=MOST_REALISTIC_P20 p100=MOST_REALISTIC_P100 \
  alone=MOST_REALISTIC_alone_P10 handover=MOST_REALISTIC_handover_P10 nc=MOST_REALISTIC_noceil_P10:MOST_REALISTIC_P10
```

`analyse_towercount.py` checks for each scenario that variant A equals the reported run (`island_by_seed.csv` and
every column of `nuraghe_manhours_runs.csv.gz`) and writes `outputs/towercount_summary_table.csv`.
