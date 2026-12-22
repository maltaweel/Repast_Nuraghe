SUPERSEDED: implemented 2026-11-05 ~05:20, see DECISION_LOG D-040 (commit d8ba8cf). Kept for the row inventory + wet-inputs pending list.

# §16.1 haul_profile implementation plan (recon done 2026-11-05 ~05:00, D-040 pending)

Row inventory (14 rows carrying switch.haul_profile):
- PURE-ENGINE, 9 rows: R005 (load_ph_per_t + stage_rates combined), R075/R236 (walk,
  min_kg 1000 / 0), R156 (load both rules), and the pull rows R014/R111/R153/R157/R174/R252
- WET, 4 rows (R040, R161, R238, R239): inputs PRESENT and hash-verified
  (an earlier ls | head truncated the listing and read as missing; corrected).
  data/inputs/extra/{sardinia_drag_cost_8dir_mu02812|mu0228|mu019}_25832_int.tif,
  sardinia_wetground_classes_25832.tif, site_wetground.csv, sardinia_rivers_25832.shp.
  All files sit in data/inputs/extra/ and verify against SHA256SUMS.txt. The
  refusal is about the unimplemented wet rule, not missing inputs.
- moves:c03 pricing (needed by R014/R111/R153/R157/R174/R252): convention CONFIRMED
  from build_kbest.reprice (src/build_kbest.py:175): per-move integer cost read at the
  QUARRY-SIDE cell of each move, direction-indexed 8-dir raster, route cost = sum.
  The mu-0.3 per-move costs are already stored per face: npz moves03::<uid>, face
  slice = mstart : mstart + n_cells - 1 with mstart = offs[f.k] - f.k (see
  tower_transport's track branch for the exact slicing). So C03 = float(m03[slice].sum()).
  Fallback when paths missing (f.k < 0): keep the rule's own C (log-free, cannot occur
  on the full island: all 7,167 sites have paths).

Engine changes (tower_transport tech path only; the rows never touch the sea or
tower-formula paths):
- rule = "long" if rails else "short"; prof = switch.haul_profile.get(rule, {})
- pull: prof.pull_kg replaces f_person_kgf/mu when present (also sizes hands cap per
  spec; note: v2 land path has no split rule, so "sizes block splits" is a no-op here,
  same as headline - logged in D-040)
- C: prof.moves == "c03" -> C = sum of the face's m03 moves, else f.C01/f.C38 as now
- speed: prof.speed_ms replaces drag_speed_ms in the C leg only (L leg stays
  return_walk_ms)
- load_ph_per_t: per-piece load time = (masses/1000) x rate replaces the flat
  load_unload_h (halved on relay legs, mirroring _trip's load_full flag); makes trip
  per-piece vectors: trip_i = C/speed/3600 + max(L,min)/return/3600 + load_i
- walk rule (switch.haul_profile.walk): per piece m >= min_kg with
  cw = max(min_crew, ceil(m/kg_per_person)) <= c.builders:
  cost = min(sledge (rule's normal), cw x trip(C, L, speed=walk speed_ms, load=load_h));
  other pieces sledged. C = the rule's own C (walk rows never combine with moves).
  min_crew gate is per piece; no pull/split interaction (logged FREE if ambiguous).
- trip() gains per-piece support or a vector sibling; relay leg halves the load part
  exactly as load_full does now.

Harness: add "switch.haul_profile" to SUPPORTED_V2 AND V2_FORCED (V2_FORCED is what
routes to v2 - see D-039).

Tests (mirroring the 9 §10 tests): pull replacement exact, moves c03 == sum(m03) on a
paths-backed face, speed override in the C leg, load per-piece with relay halving, walk
min() selection + cw gate + min_kg threshold, R005 combined row end-to-end, headline
unchanged (haul_profile absent == byte-identical paths).

QUEUE NOTE: R005/R014 and the family sit EARLY in RUN_LIST order; the current queue
generation (PID from 03:59) already skipped them. After landing + tests pass: restart
the queue in the SAME pass at a cell boundary (MEMORY rule: never via a watcher).
Progress post (06:25 cron): DO NOT claim wet inputs are missing (they are not).
