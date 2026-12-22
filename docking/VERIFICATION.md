# Verification of the cleaning of the docking-arm code

The trees in `arm1_claude/` and `arm2_glm/` are the arms' code as delivered for this release (git archives of the
arms' repositories at the commits named in `README.md`, no history), with comment lines naming people, host paths and
infrastructure details removed or reworded, and the files listed in `README.md` left out. This file shows that
nothing else changed.

Produced on 22 December 2026 with `verify_cleaning.py` (this folder; Python standard library only, imports and runs
nothing from the trees), once per tree, with the original tree as first argument and the published tree as second.
The original trees are archived with the data package; `ORIGINAL_SHA256SUMS` lists every file of them, and the
`--sums` check below shows that the trees used here are exactly those files.

## What the checks mean

| status | meaning |
|---|---|
| SAME | byte-identical |
| AST-IDENTICAL | Python: the parsed programs (`ast.dump`) are equal once docstrings are removed; comments are not part of the AST. The program is unchanged |
| COMMENT-ONLY | shell / YAML: equal once `#` comments and blank lines are removed |
| STRINGS-ONLY | Python: equal once every string literal is blanked; only message or label text changed (a skip reason, a status message) |
| CODE-CHANGED | other change in a code file; only the declared changes below occur |
| DOC-EDITED | documentation file edited (names, host paths, quoted run results) |
| RENAMED | file renamed (declared with `--renamed`); the content status follows in brackets |
| DROPPED | file not published (listed in `README.md`) |

The script fails (exit 1) if any file under `model/`, `model_b/` (arm 1) or `src/model/` (arm 2) is worse than
AST-IDENTICAL / COMMENT-ONLY, if a CODE-CHANGED / STRINGS-ONLY file is not in the declared list, or if the original
tree does not match `ORIGINAL_SHA256SUMS`. All four trees pass.

## Result in brief

- Engines: every file of arm 1's `model/` (engine A) and `model_b/` (engine B) and of arm 2's `src/model/` (engines A
  and B) is SAME, AST-IDENTICAL or COMMENT-ONLY. The models' code is unchanged.
- `code_version()` hashes the bytes of every `*.py` / `*.yaml` of the engine folder, comments included, so the
  cleaned trees have new values. The original values are the ones the article cites:

| tree | engine | original code_version (article) | published (cleaned) tree |
|---|---|---|---|
| `arm1_claude/v_0e170ce` | A (`model/`) | 1a20a49eb5e7 | 857f8c590c35 |
| `arm1_claude/v_1616078` | A (`model/`) | 20f85deaec2b | d72c97fac697 |
| `arm1_claude/v_3e83ddc` | A (`model/`) | 383b8c83ff65 | 7708844d5d73 |
| all three arm-1 trees | B (`model_b/`, identical in the three) | 68a09fa8c93f | 78d1ba53c1aa |
| `arm2_glm/v_e378e956` | A and B | (arm 2 records its git commit, 563174b9 for engine A; engine B: run commit af0fc4d8, code byte-identical to e378e956; no source hash) | - |

- Declared changes outside the engines (CODE-CHANGED / STRINGS-ONLY), all in run scripts, tools, tests or
  configuration metadata:
  - arm 1 (each tree): the run scripts `scripts/clean_*.sh` changed into the arm's folder by a host path; they now
    use `cd "$(dirname "$0")/.."`, and `clean_checkpoint.sh` uses `$PWD` for the same folder.
    `scripts/fetch_nurnet_sites.py` found its data-access tool by a host path; it now reads `NURNET_CLI` (default
    `nurnet`). Three status messages in `scripts/runlist.py` and the skip reasons of six tests in
    `tests/test_add4b_L2.py` / `test_add4b_L3.py` named the project lead; they now say "the lead".
    Declared list: `scripts/clean_L2L3.sh,scripts/clean_checkpoint.sh,scripts/clean_full.sh,scripts/clean_full_L2L3.sh,scripts/clean_full_L2L3_part2.sh,scripts/clean_full_L2L3_part3.sh,scripts/clean_full_L2L3_part4.sh,scripts/clean_full_L2L3_part5.sh,scripts/fetch_nurnet_sites.py,scripts/runlist.py,tests/test_add4b_L2.py,tests/test_add4b_L3.py`.
  - arm 2: `src/preprocess.py` (input preparation from the project's database, not run by the model) had the
    location of a credentials file, the database role, host, port and database name as defaults; it now reads them from
    the environment (`GEO_DB_SECRET`, `GEO_DB_USER`, `GEO_DB_NAME`, optional `GEO_DB_HOST` default `localhost`,
    `GEO_DB_PORT` default `5432`). `src/r306_finish.sh`, `src/r306_resume.sh`, `src/fetch_glo30.sh` and
    `tools/build_b_tables.sh` used host paths; they now use the arm's folder (`cd "$(dirname "$0")/.."`, `$PWD`,
    relative paths). The `origin` text of the site file in `config.yaml` (metadata, read by no code) and one line of the
    README text that `src/aggregate.py` writes named the project lead; they now say "the lead" / "the project lead".
    Declared list: `config.yaml,src/aggregate.py,src/fetch_glo30.sh,src/preprocess.py,src/r306_finish.sh,src/r306_resume.sh,tools/build_b_tables.sh`. Renamed (no version tag in a published path):
    `docs/engine-a-v2-plan.md` -> `docs/engine-a-version-2-plan.md` (the one comment that names it, in
    `src/run_harness.py`, follows).
- Arm 2, engine A: apart from comments (AST-IDENTICAL above), the engine-A files of `v_e378e956` are byte-identical
  to the code snapshot archived with arm 2's sample run on commit 563174b9 (10 November 2026); between 563174b9 and
  e378e956 only `src/model/engine_b.py`, `src/model/batch_engine_b.py` and `tests/test_engine_b.py` differ.

Run with `--details` to see the changed lines and literals themselves (they quote the removed text, so that output
is not reproduced here; it can be produced from the archived originals).

## Output

```
### arm1_claude/v_0e170ce
$ python3 verify_cleaning.py <original>/arm1_claude/v_0e170ce arm1_claude/v_0e170ce --sums ORIGINAL_SHA256SUMS --prefix arm1_claude/v_0e170ce --allow <declared files>
DOC-EDITED     docs/INTERFACE.md
DOC-EDITED     docs/MODEL_CHOICES.md
DOC-EDITED     docs/MODEL_CHOICES_B.md
DOC-EDITED     docs/audit/ADD-4_logic_fixes.md
DROPPED        docs/audit/ADD4_response_engineA.md
DROPPED        docs/audit/ADD4_response_engineB.md
DROPPED        docs/audit/OP085_audit.md
DROPPED        docs/audit/OP085_response_engineA.md
DROPPED        docs/audit/OP085_response_engineB.md
AST-IDENTICAL  model/inputs.py
AST-IDENTICAL  model/outputs.py
COMMENT-ONLY   model_b/constants.yaml
AST-IDENTICAL  model_b/params.py
AST-IDENTICAL  model_b/prep_haul.py
COMMENT-ONLY   scenarios/runs/HAUL10.yaml
COMMENT-ONLY   scenarios/runs/L2L3_HAUL10.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R002.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R007.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R008.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R009.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R016.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R019.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R038.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R053.yaml
COMMENT-ONLY   scenarios/spec_addendum.yaml
CODE-CHANGED   scripts/clean_L2L3.sh
CODE-CHANGED   scripts/clean_checkpoint.sh
CODE-CHANGED   scripts/clean_full.sh
CODE-CHANGED   scripts/clean_full_L2L3.sh
CODE-CHANGED   scripts/clean_full_L2L3_part2.sh
CODE-CHANGED   scripts/clean_full_L2L3_part3.sh
CODE-CHANGED   scripts/clean_full_L2L3_part4.sh
CODE-CHANGED   scripts/clean_full_L2L3_part5.sh
CODE-CHANGED   scripts/fetch_nurnet_sites.py
COMMENT-ONLY   scripts/gzip_banked.sh
AST-IDENTICAL  scripts/prep_site_rails.py
AST-IDENTICAL  scripts/run_batched.py
AST-IDENTICAL  scripts/run_seeds_parallel.py
STRINGS-ONLY   scripts/runlist.py
AST-IDENTICAL  tests/test_add4b_D066_inert.py
STRINGS-ONLY   tests/test_add4b_L2.py
STRINGS-ONLY   tests/test_add4b_L3.py
AST-IDENTICAL  tests/test_gate_D058_rails.py
summary: AST-IDENTICAL 9, CODE-CHANGED 9, COMMENT-ONLY 13, DOC-EDITED 4, DROPPED 5, SAME 718, STRINGS-ONLY 3
code_version model/: original 1a20a49eb5e7  cleaned 857f8c590c35
code_version model_b/: original 68a09fa8c93f  cleaned 78d1ba53c1aa
original tree vs ORIGINAL_SHA256SUMS (arm1_claude/v_0e170ce/): 761/761 files match; 0 file(s) of the tree not listed
result: OK
exit 0

### arm1_claude/v_1616078
$ python3 verify_cleaning.py <original>/arm1_claude/v_1616078 arm1_claude/v_1616078 --sums ORIGINAL_SHA256SUMS --prefix arm1_claude/v_1616078 --allow <declared files>
DOC-EDITED     docs/INTERFACE.md
DOC-EDITED     docs/MODEL_CHOICES.md
DOC-EDITED     docs/MODEL_CHOICES_B.md
DOC-EDITED     docs/audit/ADD-4_logic_fixes.md
DROPPED        docs/audit/ADD4_response_engineA.md
DROPPED        docs/audit/ADD4_response_engineB.md
DROPPED        docs/audit/OP085_audit.md
DROPPED        docs/audit/OP085_response_engineA.md
DROPPED        docs/audit/OP085_response_engineB.md
AST-IDENTICAL  model/inputs.py
AST-IDENTICAL  model/outputs.py
COMMENT-ONLY   model_b/constants.yaml
AST-IDENTICAL  model_b/params.py
AST-IDENTICAL  model_b/prep_haul.py
COMMENT-ONLY   scenarios/runs/HAUL10.yaml
COMMENT-ONLY   scenarios/runs/L2L3_HAUL10.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R002.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R007.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R008.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R009.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R016.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R019.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R038.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R053.yaml
COMMENT-ONLY   scenarios/spec_addendum.yaml
CODE-CHANGED   scripts/clean_L2L3.sh
CODE-CHANGED   scripts/clean_checkpoint.sh
CODE-CHANGED   scripts/clean_full.sh
CODE-CHANGED   scripts/clean_full_L2L3.sh
CODE-CHANGED   scripts/clean_full_L2L3_part2.sh
CODE-CHANGED   scripts/clean_full_L2L3_part3.sh
CODE-CHANGED   scripts/clean_full_L2L3_part4.sh
CODE-CHANGED   scripts/clean_full_L2L3_part5.sh
CODE-CHANGED   scripts/fetch_nurnet_sites.py
COMMENT-ONLY   scripts/gzip_banked.sh
AST-IDENTICAL  scripts/prep_site_rails.py
AST-IDENTICAL  scripts/run_batched.py
AST-IDENTICAL  scripts/run_seeds_parallel.py
STRINGS-ONLY   scripts/runlist.py
AST-IDENTICAL  tests/test_add4b_D066_inert.py
STRINGS-ONLY   tests/test_add4b_L2.py
STRINGS-ONLY   tests/test_add4b_L3.py
AST-IDENTICAL  tests/test_gate_D058_rails.py
summary: AST-IDENTICAL 9, CODE-CHANGED 9, COMMENT-ONLY 13, DOC-EDITED 4, DROPPED 5, SAME 718, STRINGS-ONLY 3
code_version model/: original 20f85deaec2b  cleaned d72c97fac697
code_version model_b/: original 68a09fa8c93f  cleaned 78d1ba53c1aa
original tree vs ORIGINAL_SHA256SUMS (arm1_claude/v_1616078/): 761/761 files match; 0 file(s) of the tree not listed
result: OK
exit 0

### arm1_claude/v_3e83ddc
$ python3 verify_cleaning.py <original>/arm1_claude/v_3e83ddc arm1_claude/v_3e83ddc --sums ORIGINAL_SHA256SUMS --prefix arm1_claude/v_3e83ddc --allow <declared files>
DOC-EDITED     docs/INTERFACE.md
DOC-EDITED     docs/MODEL_CHOICES.md
DOC-EDITED     docs/MODEL_CHOICES_B.md
DOC-EDITED     docs/audit/ADD-4_logic_fixes.md
DROPPED        docs/audit/ADD4_response_engineA.md
DROPPED        docs/audit/ADD4_response_engineB.md
DROPPED        docs/audit/OP085_audit.md
DROPPED        docs/audit/OP085_response_engineA.md
DROPPED        docs/audit/OP085_response_engineB.md
AST-IDENTICAL  model/inputs.py
AST-IDENTICAL  model/outputs.py
COMMENT-ONLY   model_b/constants.yaml
AST-IDENTICAL  model_b/params.py
AST-IDENTICAL  model_b/prep_haul.py
COMMENT-ONLY   scenarios/runs/HAUL10.yaml
COMMENT-ONLY   scenarios/runs/L2L3_HAUL10.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R002.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R007.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R008.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R009.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R016.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R019.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R038.yaml
COMMENT-ONLY   scenarios/runs/L2L3_R053.yaml
COMMENT-ONLY   scenarios/spec_addendum.yaml
CODE-CHANGED   scripts/clean_L2L3.sh
CODE-CHANGED   scripts/clean_checkpoint.sh
CODE-CHANGED   scripts/clean_full.sh
CODE-CHANGED   scripts/clean_full_L2L3.sh
CODE-CHANGED   scripts/clean_full_L2L3_part2.sh
CODE-CHANGED   scripts/clean_full_L2L3_part3.sh
CODE-CHANGED   scripts/clean_full_L2L3_part4.sh
CODE-CHANGED   scripts/clean_full_L2L3_part5.sh
CODE-CHANGED   scripts/fetch_nurnet_sites.py
COMMENT-ONLY   scripts/gzip_banked.sh
AST-IDENTICAL  scripts/prep_site_rails.py
AST-IDENTICAL  scripts/run_batched.py
AST-IDENTICAL  scripts/run_seeds_parallel.py
STRINGS-ONLY   scripts/runlist.py
AST-IDENTICAL  tests/test_add4b_D066_inert.py
STRINGS-ONLY   tests/test_add4b_L2.py
STRINGS-ONLY   tests/test_add4b_L3.py
AST-IDENTICAL  tests/test_gate_D058_rails.py
summary: AST-IDENTICAL 9, CODE-CHANGED 9, COMMENT-ONLY 13, DOC-EDITED 4, DROPPED 5, SAME 717, STRINGS-ONLY 3
code_version model/: original 383b8c83ff65  cleaned 7708844d5d73
code_version model_b/: original 68a09fa8c93f  cleaned 78d1ba53c1aa
original tree vs ORIGINAL_SHA256SUMS (arm1_claude/v_3e83ddc/): 760/760 files match; 0 file(s) of the tree not listed
result: OK
exit 0

### arm2_glm/v_e378e956
$ python3 verify_cleaning.py <original>/arm2_glm/v_e378e956 arm2_glm/v_e378e956 --sums ORIGINAL_SHA256SUMS --prefix arm2_glm/v_e378e956 --allow <declared files> --renamed docs/engine-a-v2-plan.md=docs/engine-a-version-2-plan.md
CODE-CHANGED   config.yaml
DOC-EDITED     docs/core-rates.md
DOC-EDITED     docs/data-inventory.md
RENAMED        docs/engine-a-v2-plan.md -> docs/engine-a-version-2-plan.md (doc-edited)
DOC-EDITED     docs/lit-inventory.md
DOC-EDITED     docs/model-design.md
DOC-EDITED     docs/papers-notes.md
DOC-EDITED     docs/parameters-proposal.md
DOC-EDITED     docs/run-list-estimate.md
DOC-EDITED     docs/scenario-register.md
STRINGS-ONLY   src/aggregate.py
AST-IDENTICAL  src/build_kbest.py
CODE-CHANGED   src/fetch_glo30.sh
AST-IDENTICAL  src/haul_reference.py
AST-IDENTICAL  src/model/batch_engine_a.py
AST-IDENTICAL  src/model/batch_runner.py
AST-IDENTICAL  src/model/blocks.py
AST-IDENTICAL  src/model/sites.py
CODE-CHANGED   src/preprocess.py
CODE-CHANGED   src/r306_finish.sh
CODE-CHANGED   src/r306_resume.sh
DROPPED        src/ragq.py
AST-IDENTICAL  src/run_harness.py
AST-IDENTICAL  src/sourcing.py
AST-IDENTICAL  tests/test_engine_a.py
CODE-CHANGED   tools/build_b_tables.sh
summary: AST-IDENTICAL 9, CODE-CHANGED 6, DOC-EDITED 8, DROPPED 1, RENAMED 1, SAME 25, STRINGS-ONLY 1
original tree vs ORIGINAL_SHA256SUMS (arm2_glm/v_e378e956/): 51/51 files match; 0 file(s) of the tree not listed
result: OK
exit 0
```
