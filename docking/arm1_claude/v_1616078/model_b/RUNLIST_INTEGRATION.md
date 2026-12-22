# How scripts/runlist.py dispatches engine-B rows

Engine B (SCENARIOS.md 19-20, `model_b/`) serves the 87 rows whose overrides contain `engine=daybased`
(families daybased_baseline 1, daybased_cooperation 14, daybased_literature 24, daybased_parameter_ends 48).
**`scripts/runlist.py` was edited for this (D049, coordinator's extra task; D050).** The engine-B dispatch is in
runlist.py itself; this file describes what is there (corrected by D056, audit OP085 B6: an earlier version wrongly
described the dispatch as still to be added). Engine-A dispatch is unchanged by it.

## 1. `analyse()` -> `analyse_b()`: classify engine-B rows
- `analyse()` hands any row whose pairs contain `engine=daybased` to `analyse_b(a, pairs)` before the engine-A
  checks (face table / face variants, tower base, switches, networks are not applied to engine-B rows).
- `analyse_b()`:
  - puts **every** pair (including `engine`, `daybased.*`, `stone.*`, `time.*`, `sea.*`, `ramp.*`) into
    `a["overrides"]` and sets `a["engine"] = "b"`;
  - writes the overrides to a temporary scenario file and resolves it with `model_b.params.resolve` (unknown keys
    and bad values raise; the row is then `refused` with the message);
  - sea check with engine B's own `p` (engine B does not inherit the headline's `sea.sea_kn=2` or
    `time.phase_frac=0.1`, MODEL_CHOICES_B B01/B02): `sea.sea_kn` none -> the row must name no sea tables; else
    `sea_tables` must be `data/inputs/sea_sets/<set>/sites_haul_sea<kn>kn.csv` at that speed and exist;
  - haul tables: a row whose `daybased.lit.haul` is a key of `model_b.haul.TABLE_FILES` needs
    `data/processed/engineb/haul_<table>.csv` (with its `.json` sha256 sidecar); if missing the row is `blocked`
    ("run ... -m model_b.prep_haul"). Since D056 that covers mu0.38, mu0.1, mu0.05, mu0.5 and buildstone_mu0.1
    (the `lcp_*` least-cost tables) besides buildstone and complexfar. Realistic rows read `lcp_mu038` / `lcp_mu01`
    inside `model_b.haul.site_specs` (it raises the same message if they are missing);
  - `klass` = `refused` if anything is missing, else `blocked` / `ready`.

## 2. `scenario_dict()` / `write_scenario()`
Same format as engine A. For engine-B rows (`a["engine"] == "b"`):
- `overrides` = all pairs, including `engine: daybased`;
- `sea_tables` = the row's column as is (not derived from the headline `p`);
- `family` is written (engine B uses `family == daybased_literature` to add the literature columns; R057 lit_webster
  has no `daybased.lit*` key).
`model_b/rows.py` (`daybased_rows()`) builds the same dicts from RUN_LIST.tsv; tests compare the two (87/87).

## 3. `run_cell()`: the command
`run_cell()` builds the engine-A command and, for engine-B rows, inserts `--engine b`
(`cmd[2:2] = ["--engine", "b"]`): `<python> scripts/run_seeds_parallel.py --engine b --procs P --seeds s0 s1
--scenario runs/<sname> --out DIR`. The interpreter is `sys.executable` (D054). run_seeds_parallel.py then runs
`model_b.run --scenario-yaml scenarios/runs/<sname>.yaml` per worker. The `sites` list of a smoke scenario restricts
the island exactly as for engine A.

## 4. After the run (in `run_cell()`)
- Completion: counts `seed_*/island_b.json` (not `island_s22.json`); per-seed `finished` is in that file.
- Signature / timing: `signature_w*.json` and `timing_w*.json` (keys `run_signature`, `seconds_per_seed`), merged as
  for engine A.
- Summaries: `python -m model_b.summarise <run dir>` (instead of summarise_run.py / model.aggregate / summarise_s22)
  -> `summary_b.csv` (per seed), `summary_b.json` (mean / sd / min / max / n of island_days, island_mh,
  island_mh_transport, island_mh_other, island_mh_idle, island_mh_help, island_stone_kg, n_helpers_total,
  n_splits_total; `_all_finished`), `aggregate_b_sites.csv`.
- Run record: island time = `summary_b.json["island_days"]`, island MH = `["island_mh"]` (section 22: island days =
  max over sites of start_day + days - 1, or days if unphased).
- Per-seed files: `seed_XXX/sites_b.csv` (section 22 columns in order: seed, UID, TWR_N, elapsed_h, days, builders,
  n_blocks, stone_kg, n_coop, n_splits, n_helpers, mh_total, mh_transport, mh_other, mh_idle, mh_help, then
  mh_quarry, mh_dress, mh_build, mh_lift, ox_h for literature runs, then phase, start_day when phased, then
  run_signature) and `seed_XXX/island_b.json`.

## 5. Processes and memory (`auto_procs()`)
`auto_procs()` uses `est = 900 MB if daybased.inter_site_help else 400 MB`, procs = min(MAX_PROCS, MEM_BUDGET_MB //
est). Measured (D050): whole island, one process, 4.3-7.7 s per seed and 0.32-0.34 GB without help; with help
(R064, R214, R384, R385) up to ~10 s per seed and 0.50-0.83 GB.

## 6. Snapshots
A frozen release copy must include `model_b/` (code) and see `data/processed/engineb/` (data is symlinked). The
release_r3 snapshot predates D056: it reads the superseded re-priced tables (`haul_hybrid_mu005/_mu05`,
`haul_buildstone_mu01`) and the face-table C038 / C01, which are therefore kept unchanged; D056 writes new `lcp_*`
files.
