# Docking arms: code of the two re-implementations

This folder holds the code of the two docking arms of the article: two independent re-implementations of the model,
written from its written specification (the docking package: specification as sent, addenda a-k and the numbered
instruction log; see `../reproducibility/README.md`) by two AI agents.

- **Arm 1**: Claude Opus 5.5 (folder `arm1_claude/`)
- **Arm 2**: GLM-5.3-Flash (folder `arm2_glm/`)

Each arm has two engines, as the specification asks: engine A (season-based) and engine B (day-based). Appendix S3
of the article describes the docking, the comparison and the code version behind every arm value reported.

## Which tree produced which reported values

The final comparison set (Appendix S3, table "Code version and regression status") has 60 cells: 48 on engine A,
12 on engine B, 100 seeds each. The docking extension (Appendix S3, "Docking extension") adds 20 engine-A cells.

| folder | arm's commit | engine A: `model/` code_version | engine B: `model_b/` code_version | reported values |
|---|---|---|---|---|
| `arm1_claude/v_0e170ce` | 0e170ce | 1a20a49eb5e7 | 68a09fa8c93f | final set: 19 engine-A cells (rerun under addendum k2); docking extension: 20 cells |
| `arm1_claude/v_3e83ddc` | 3e83ddc | 383b8c83ff65 | 68a09fa8c93f | final set: 28 engine-A cells |
| `arm1_claude/v_1616078` | 1616078 | 20f85deaec2b | 68a09fa8c93f | final set: engine-A cell R019 (maintenance on); the tree compared in Appendix S3, "The three codes" |
| (all three arm-1 trees) | | | 68a09fa8c93f | final set: 12 engine-B cells (`model_b/` is byte-identical in the three trees) |
| `arm2_glm/v_e378e956` | e378e956 | engine A identical to commit 563174b9 | head of the engine-B fix branch | final set: 48 engine-A cells (563174b9) and 12 engine-B cells (run commit af0fc4d8; code byte-identical to e378e956, confirmed by the arm's own run record and commit timestamps) |

The code_version values are those of the **original** trees, as cited in the article. Arm 1 computes them with
`code_version()` in `model/params.py` and `model_b/params.py`: the first 12 hex digits of a SHA-256 over the sorted
relative path and the bytes of every `*.py` / `*.yaml` file of the engine folder, comments included. The cleaning
below changes comment bytes, so the published trees give other values (`VERIFICATION.md`); the original trees give
exactly the values above.

How the trees were identified:

- **0e170ce**: the only commit of arm 1's repository whose `model/` gives 1a20a49eb5e7 (recomputed for every commit);
  the run logs of the docking extension carry that value.
- **1616078**: the only commit whose `model/` gives 20f85deaec2b; it differs from 0e170ce only by the addendum-k2
  tower-formula change.
- **3e83ddc**: 383b8c83ff65 matches three commits (d73229f, 15435d5, 3e83ddc) whose `model/` folders are
  byte-identical (they differ only in one test and in `model_b/`), so the engine-A code behind the 28 cells is
  uniquely determined; 3e83ddc is shipped as their representative.
- **68a09fa8c93f** (arm 1, engine B): `model_b/` is byte-identical in 0e170ce, 1616078 and 3e83ddc.
- **e378e956** (arm 2): head of the arm's engine-B fix branch. Its ancestor 563174b9 is the engine-A code of the 48
  cells; between the two only `src/model/engine_b.py`, `src/model/batch_engine_b.py` and `tests/test_engine_b.py`
  (and report tables, not shipped) changed, so engine A is identical at both. Checked against the code snapshot
  archived with arm 2's sample run on 563174b9: every file except those three is byte-identical. Arm 2 records the git
  commit, not a source hash, as its code version.
  The 12 engine-B cells ran on commit af0fc4d8 (af0fc4d828a3c48d392832268c7b22366427fb49, "fix(engine-b): continuous
  dispatch day-booking"); its code (`src/`, `tests/`, `config/`) is byte-identical to e378e956 (only report tables,
  not shipped, differ). This is confirmed by the arm's own run record (its manifest of the 12 runs, committed in
  e378e956, gives code version af0fc4d8 on every row, matching the 12 run signatures) and by the commit timestamps,
  which bracket the outputs.

## Provenance

Each tree is a `git archive` of the arm's own repository at the commit named above, with no git history, filtered to
code, configuration, tests, scenario specifications and documentation. Not included: run results, reports, outputs,
logs, run caches, data files, the arms' decision logs, virtual environments, byte-code and numba caches, symbolic
links, agent memory and session files, and anything credential-like. The arms' repositories themselves are not
published.

The trees do not run on their own: they read the inputs of the docking package (parameter file, scenario
specification, run list, sea tables) and preprocessed tables built from Nurnet's data, which are not in this
repository (see `../reproducibility/README.md`).

## Cleaned for the public release

For this public release, comment lines and documentation that named people, host paths and infrastructure details
(a database role, host and port, the location of a credentials file) were removed or reworded ("the lead" for the
project lead; message times dropped), and documentation passages quoting run results were removed. **The code is
otherwise unchanged.** In detail:

- Comments and docstrings only, in every file of the engines (`model/`, `model_b/`; arm 2 `src/model/`): shown
  AST-identical (Python) or identical without comments (YAML) in `VERIFICATION.md`.
- Outside the engines, a few run scripts, tools, test skip reasons and status messages changed, all listed in
  `VERIFICATION.md`: host paths replaced by the arm's own folder or an environment variable; the database connection
  of arm 2's input preparation (`src/preprocess.py`) now read from environment variables (`GEO_DB_SECRET`,
  `GEO_DB_USER`, `GEO_DB_NAME`, `GEO_DB_HOST`, `GEO_DB_PORT`); arm 1's `scripts/fetch_nurnet_sites.py` now reads
  `NURNET_CLI`. These are code changes outside the models; none changes what a model run computes.
- Files left out (they quote run results; they stay in the archived originals):
  - arm 1 (each tree): `docs/audit/OP085_audit.md`, `docs/audit/OP085_response_engineA.md`,
    `docs/audit/OP085_response_engineB.md`, `docs/audit/ADD4_response_engineA.md`,
    `docs/audit/ADD4_response_engineB.md`
  - arm 2: `src/ragq.py` (a helper that called a private literature-search tool by host path; not model code)
- Renamed: arm 2 `docs/engine-a-v2-plan.md` -> `docs/engine-a-version-2-plan.md` (this repository keeps no version
  tags in file names); the one comment that names it follows.
- Documentation edits: arm 1 `docs/INTERFACE.md`, `docs/MODEL_CHOICES.md`, `docs/MODEL_CHOICES_B.md`,
  `docs/audit/ADD-4_logic_fixes.md`; arm 2 `docs/*.md` (names, host paths, database details; citations of the
  framework paper by its authors replaced by a reference to the repository README).

## How to verify

1. Code version of a published tree (any Python 3, from outside the tree):
   `python3 -B -c "import sys; sys.path.insert(0, 'arm1_claude/v_0e170ce'); from model import params; print(params.code_version())"`
   (needs PyYAML; or recompute the hash as described above). This gives the published value in `VERIFICATION.md`.
2. With the archived original trees (data package): check them against `ORIGINAL_SHA256SUMS` (`sha256sum -c` in a
   folder holding `arm1_claude/v_*/` and `arm2_glm/v_*/` of the originals); their `code_version()` gives the values in
   the table above; then
   `python3 verify_cleaning.py <original>/arm1_claude/v_0e170ce arm1_claude/v_0e170ce --sums ORIGINAL_SHA256SUMS --prefix arm1_claude/v_0e170ce --allow <declared files>`
   (the declared files are listed in `VERIFICATION.md`) shows that the published tree differs from the original only
   as described. `VERIFICATION.md` holds the output of this check for all four trees.
3. `SHA256SUMS` lists the SHA-256 of every file of this folder (`cd docking && sha256sum -c SHA256SUMS`).

The original trees, with the original code_version values cited in the article, are archived with the data package.

## Files

| file | content |
|---|---|
| `arm1_claude/v_0e170ce/`, `v_1616078/`, `v_3e83ddc/` | arm 1, three trees (full trees: they share most files, which git stores once) |
| `arm2_glm/v_e378e956/` | arm 2 |
| `ORIGINAL_SHA256SUMS` | SHA-256 of every file of the original trees, and their code_version values |
| `VERIFICATION.md` | the cleaning check, its output, original and published code_version values |
| `verify_cleaning.py` | the check (Python standard library only) |
| `SHA256SUMS` | SHA-256 of every file of this folder |

## Licence

Same as the repository: MIT (`../LICENSE`).
