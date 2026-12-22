# Engine A v2 plan (run-list spec, SCENARIOS.md 2026-11-04)

The run list redefines engine A precisely (task chain per tower, Q-learning dimensions,
help modes, tracks, relays, per-stage MH accounting §22). The v1 season-pool engine
(simulate.py) produced R002 and stands as a compared record (results/headline/, signature
cf83d56a1e4df0cc); the list's own headline rows (R002/R004) re-run on v2. Engine code is
mine (the lead: "the code is yours"); the spec's formulas, RNG streams and MH accounting are
the contract; everything the spec leaves open is logged in DECISION_LOG.md as FREE.

## Architecture

- `src/model/engine_a.py`: one module, per-seed island simulation.
  - Site setup on the site stream `default_rng([seed, uid_int])`, draw order fixed per
    §19.2/§3.2: (tower-formula base: U first, then blocks) / (headline: residents, then
    blocks), then rule-specific draws (patchwork, rifascio, size_draw) each on their own
    stream ids.
  - Tasks: per tower, chain quarry -> dress -> [track] -> transport (per block: whole
    route or relay legs) -> build (walling; lift folded per stage split). Extra units
    (§12) append further "towers"; repair (§13) is a build-stage task.
  - Seasons: cohort / unphased start rules (§5), demographic growth (§9), safety stop
    `time.max_seasons`.
  - Cooperation per task: candidates (§4.1 order), acceptance logit or accept_fixed or
    tie p_tie (§7), help join/handover (§4.2), trust updates, defectors, tracks (§4.3),
    shared quarries, levy (§15.1), masons (§15.2).
  - Q-learning per site over dimensions (face, req_*, relay, track) with first-tower
    face prior; imitation (§4.1); skill b per stage; within-site learning (headline).
  - Outputs §22: per seed/site CSV (uid, builders, mh_* columns, start/finish, tonnes,
    phase/day columns, switch columns); batch runner = seed-parallel per the lead's rule.
- `src/model/engine_b.py`: day-based model (§19-20), own module, shared tables.
- `src/run_harness.py`: dispatch by `engine` key, per-cell resolved YAML, sea table per
  row, output `results/<run_id>/<cell>/`.

## Derived-data prerequisites

1. k-best quarry faces (k_quarries=5): `src/build_kbest.py` extends the PASSED
   haul_reference search — same heap/relaxation, no early stop; faces = first-popped cell
   of each distinct outcrop region (8-connected components per class, my definition,
   logged); face 0 must reproduce data/used/haul_tables.csv exactly (self-check); routes
   re-priced at mu 0.38 / 0.1 as passed; paths stored (npz int32) for the track rule.
2. stones7 k-best (R306-style, winner face already passed), buildstone sets + complexfar
   + mu 0.05/0.5 searches for engine B lit hauls.

## Implementation slices (each ends subset-tested)

1. Core: tower-formula base + unphased start + handover/join + requests/acceptance/trust/
   defectors/specialisation + skill + setup + faces + Q-learning + imitation + §22 outputs.
   Acceptance test: rules_A0_verify seed 1, small subset = closed-form island MH.
2. Rule sets A1-A5 + factorial + tracks + shared quarries + relays + sea faces (sea5kn).
3. Headline-rule path (tech_rules on: joints/scree, dress tiers, stair/lever, learning,
   density) + phasing + population family + one_value/leave_one_out + help_mode.
4. Switch families: food, construction (§14.1-14.13), extra_masonry, maintenance, levy,
   master_masons, demography, build_order, stage_rates, haul_variant, single_site.
5. Networks (§7): provided group/tie tables, shapes hub/chain/kmeshK/complete regenerated
   from group tables by the §7 rules, smallworld read from provided tie lists, reach,
   tie_loss_refusals, region filters, partners, P_D7/P_learning/P_track variants.
6. Engine B (§19-20) + its haul table variants + parameter ends.
7. Harness end-game: 640-cell scheduling, per-run reporting, run order per the estimate doc.

## Execution gates (the lead's rules)

- No full 100-seed batch without his go and the settled cap; runs scheduled one arm at a
  time; R308+ wait for his start. Subset runs (<= a few seeds) are free.
- Every prep table that gates a family goes to the lead for a check before its family runs
  (R306-style), except where the row says provided.
