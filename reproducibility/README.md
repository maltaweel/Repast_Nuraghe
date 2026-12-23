# Reproducing the paper (revision)

This folder links every table and figure of the article to the script that produces it and to the model output files
it reads. It also holds the code of the runs added in the revision. Model results are not published in this
repository: the output files named below go into the archived results package, which will be deposited with a DOI
on acceptance.

## What this release fixes

| Item | Where | Identity |
|---|---|---|
| Reference model code of every reported run | `code/` | unchanged since commit `440e66d`, the version submitted with the article; SHA-256 of every file in `CODE_SHA256SUMS` (`cd code && sha256sum -c ../CODE_SHA256SUMS`) |
| Configuration of every reported run | `config/config_full_audited.yaml`, `config/scenarios/`, `config/queue.tsv` | as at `440e66d` |
| Runs added in the revision (season-length check runs, extra seeds) | `reproducibility/revision/queue_revision.tsv` | run with `code/` and the configurations above (below) |
| Post-processing of the revision runs | `reproducibility/revision/*.py` | SHA-256 in `reproducibility/SHA256SUMS` |
| Docking package (final specification, addenda, instruction log) | not in this repository (see below) | `reproducibility/docking_package_SHA256SUMS` |
| Code of the two docking arms (the re-implementations) | `docking/` (from `revision-2`) | code versions of the original trees and SHA-256 of their files in `docking/ORIGINAL_SHA256SUMS`; cleaning check in `docking/VERIFICATION.md`; `docking/SHA256SUMS` |
| Tower-count sensitivity (imputed tower counts) | `reproducibility/revision/towercount/` (from `revision-3`) | run with `code/` (unchanged) and the configurations there; SHA-256 in `reproducibility/SHA256SUMS` |

Release tags: `submitted-2026-11` (commit `440e66d`, the version submitted), `revision-1` (the revised version),
`revision-2` (adds the docking arms' code in `docking/`) and `revision-3` (this version: adds the tower-count
sensitivity runs in `revision/towercount/`; model code and the configurations of the reported runs unchanged).

## The final specification and the docking package

The final specification under test is the written specification as sent (brief, parameter file, scenario
specification and run list) plus addenda a-k (with the scope note k2), released with the numbered instruction log
(main text, Section 3.3; Appendix S1). Together they form the docking package of the article's Supplementary Data
(package of 14 November 2026: `01_specification/`, `02_addenda/`, `03_instruction_log/`, `README.md`).

The package is not in this repository: the instruction log and some specification texts quote values from model runs,
which this repository does not publish. It accompanies the article and goes into the archived package. Its file list
and the SHA-256 of every file are in `docking_package_SHA256SUMS`, so a copy can be checked against this release
(`sha256sum -c docking_package_SHA256SUMS` in the package folder). SHA-256 of the package archive
`docking_package_2026-11-14.zip`: `7e786807cbc3f17f0b87d51c9dc1898e922337e7077c90cc09a900d640cd38c5`.

The code of the two re-implementations (docking arms) is in `docking/` (see `docking/README.md`): for each arm the
tree behind the arm values reported in Appendix S3, with their code versions. For the public release the trees are
cleaned of names, host paths and infrastructure comments; `docking/VERIFICATION.md` shows, with an AST-identity check
against the original trees, that the code is otherwise unchanged. The original trees, which give the code versions
cited in Appendix S3, are archived with the data package.

## Results-to-files mapping

Article numbering of the revised version. Scenario output folders are named by the scenario
(`scenarios_alliance/<scenario>/` for engine A, `scenarios_lit/<scenario>/` for engine B); each holds
`island_by_seed.csv`, `nuraghe_manhours_runs.csv.gz` (one row per seed and site) and `stats.json`. The per-seed part
files of a run (`seed_NNNN.sites.csv.gz`, `seed_NNNN.helplog.csv.gz`, ...) sit in a folder named by its run signature
(`parts/alliance_<scenario>/<signature>/`; Appendix S1, "Seed caching"). Scripts marked "archive" are deposited with
the archived package; scripts marked "here" are in this folder. The same mapping is Appendix S1, Table 9.

| Article | Script | Model outputs read |
|---|---|---|
| Table 1 (main scenarios) | none: configuration `config/config_full_audited.yaml` and scenario catalogue (Appendix S1) | none |
| Table 2 (components of MR) | none: configuration `config/config_full_audited.yaml` | none |
| Table 3 (sources of variation) | none (descriptive) | none |
| Table 4 (verification layers) | none (descriptive) | none |
| Table 5 (the three codes; what the arms received) | code-structure counts (Appendix S3, "The three codes"); instruction counts from the docking package's `03_instruction_log/INSTRUCTION_LOG.tsv` | frozen copies of the three codes; docking package |
| Table 6 (MR and its variants) | `paper_numbers.py` (archive); further seeds: `c_analyse.py` (here) | `scenarios_alliance/MOST_REALISTIC_{P10,P20,P100,alone_P10,handover_P10}/`, `scenarios_lit/REALISTIC/`, the Webster baseline; seeds 101-300: `outputs/rev_*_x/` of `queue_revision.tsv` |
| Table 7 (season length) | `season_derive_tab3.py`, `c_analyse.py` (here); table assembly `season_table.py` (archive) | `nuraghe_manhours_runs.csv.gz` of the MR rows at 90 days; check runs `outputs/rev_*_s40/`, `outputs/rev_*_s120/` (`b_check.py`, here) |
| Table 8, Fig. 8 (network need by tower class) | `tab3_network_need_v17.py`, `fig05_network_need_v17.py` (archive) | MR_P10, MR_P100, MR_alone_P10 and MR_handover_P10 folders |
| Table 9 (docking against the reference) | `g04_compare_f12.py`, `g06_relational_samesource_f12.py`, `s07_tables_f12.py` (archive) | `SAMPLE_FINAL_both_f12.tsv` (cell values of the reference and both arms) |
| Table 10 (readings of who built the nuraghi) | `table6_90d.py` (archive) | per-site table of the Webster scenario (median single tower) |
| Table 11 (protocol) | none (descriptive) | none |
| Fig. 1 (workflow) | `fig1_workflow.py` (archive; diagram) | none |
| Figs. 2, 3, 5, 6 | `make_figures.py` on the output of `paper_numbers.py` (archive) | all scenario folders; `caches/config_full_audited/sites_haul.csv` |
| Figs. 4, 7 | `fig_site_scenario_maps_v17.py` (archive) | the one-parameter alternatives; MR_P10, pull 47 kg, MR_P100; territories |
| Fig. 9 (labour sharing) | `fig_labour_sharing_v17.py` (numbers, territories); `build_fig9_darkisland_white_v2.py` (map) (archive) | `seed_*.helplog.csv.gz` of MR_P10 |
| Fig. 10 (who lends and who bridges) | `fig_centrality_v17_network.py` (archive) | help and request logs of MR_P10 |
| Fig. 11 (help network formation) | `fig07_network_formation_v17.py` (archive) | help logs of MR_P10, MR_P20, MR_P100 |
| Fig. 12 (Sobol indices) | `fig11_sobol.py` (archive) | `indices_sobol2.csv` (26-factor Sobol; harness in `sensitivity/sobol2/`, island-level tables in `outputs/sensitivity/sobol2/`) |
| Appendix S2, revision analyses | `extra_seed_categories.py` (here); `joint_sobol_table.py`, `d_analyse.py`, `contemporaneous_network.py` (archive) | `c_analyse.py` output; joint Sobol summary; flat-work-party run (`MOST_REALISTIC_AUDITED_LIT_POPFLAT_P10`, `config/queue.tsv`); help logs of MR_P10 |

## Runs added in the revision

`revision/queue_revision.tsv` has the same columns as `config/queue.tsv` and runs with `code/run_queue.sh` in a run
folder prepared as in the main README ("Run the queue"): configurations from `config/scenarios/`, prepared tables in
`outputs/caches/<config name>/` (`config_full_audited_alt_season40` and `_alt_season120` link the base cache, as every
configuration without its own sea tables). Each row writes its own `outputs/<label>/` (`--fresh`: no part file is
reused).

| Rows | What | Seeds |
|---|---|---|
| `rev_id90` | identity check: MR_P10 seed 1 with `code/` at 90 days, compared file by file with the reported part files of the same run signature | 1 |
| `rev_*_s40`, `rev_*_s120` | direct runs at 40 and 120 days of MR_P20, MR_P100, MR_alone_P10 and MR_handover_P10, to check the season recomputation | 1-8 |
| `rev_*_x` | extra seeds of MR_P10, MR_P20, MR_alone_P10 and MR_handover_P10 at 90 days | 101-300 |

The configurations `config_full_audited_alt_season40.yaml` / `_alt_season120.yaml` are `config_full_audited.yaml` with
`season_days` 40 / 120 (plus the definition of their own `ALT_season` scenario, not used by these rows).

```
RUN=/path/to/run; REPO=/path/to/Repast_Nuraghe; PYTHON=/path/to/python
sed -e "s|@RUN_DIR@|$RUN|g" -e "s|@PYTHON@|$PYTHON|g" $REPO/reproducibility/revision/queue_revision.tsv > $RUN/queue.tsv
cd $RUN && NURAGHE_RUN_DIR=$RUN PYTHON=$PYTHON bash code/run_queue.sh
```

Post-processing (pandas; no model run). `OUT` is the folder holding the reported scenario folders
(`scenarios_alliance/`) of `config/queue.tsv`:

| Script | Input | What it does |
|---|---|---|
| `season_rescale_check.py OUT` | MR_P10 at 90 days and the `MOST_REALISTIC_ALT_season<s>_P10` runs of `config/queue.tsv` | checks that season length only regroups the same working-day schedule, and that island seasons at any season length follow exactly from the cohort durations of the 90-day run |
| `season_derive_tab3.py OUT <scenario> [seasons]` | `nuraghe_manhours_runs.csv.gz`, `island_by_seed.csv` of a scenario at 90 days | recomputes island seasons and years at each season length (40-120 days, 5-day grid), with a self-check at 90 days |
| `b_check.py OUT RUN` | the 90-day outputs and rows `rev_*_s40` / `rev_*_s120` | compares the recomputation with the direct runs, seed by seed |
| `c_analyse.py OUT RUN <scenario>=<label> ...` | seeds 1-100 (reported) and rows `rev_*_x` | runs within the 500-year window by season length for seeds 1-100, 101-300 and 1-300, with Wilson intervals |
| `extra_seed_categories.py c_analyse_output.txt` | the saved output of `c_analyse.py` | lists the cells whose category changes between seeds 1-100 and 1-300 |

## Tower-count sensitivity

`revision/towercount/` (see its `README.md`) tests the tower counts assumed where the record gives none (`TWR_FILL = 1`
in the sites shapefile): the assumed minima (A), one more tower at each such site (B), and counts drawn from the
recorded counts of sites of the same type (C), for the engine-A rows of the article's main table, plus MR_P10 with the
population ceiling off. Only the prepared input tables change (`make_towercount_tables.py`); variant A reproduces the
reported runs file by file. The runs are in `revision/towercount/queue_towercount.tsv`, run with
`revision/towercount/run_towercount.sh` (which calls `code/run_queue.sh`).

`reproducibility/SHA256SUMS` gives the SHA-256 of every file in this folder except itself
(`cd reproducibility && sha256sum -c SHA256SUMS`). The scripts are the ones used for the article; only their
docstrings, the folder labels of the revision runs (`rev_` prefix) and one input path (now a command-line argument in
`extra_seed_categories.py`) were changed for publication.
The tower-count scripts are the ones used for the runs; only their docstrings, the folder labels of the runs (`tc_`
prefix) and their input paths (now command-line arguments) were changed for publication, and `run_towercount.sh`
replaces the host's run harness with `code/run_queue.sh`.
