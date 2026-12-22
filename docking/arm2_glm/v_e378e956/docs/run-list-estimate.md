# Run-list finish estimate (updated 2026-11-05 03:00, after OOM-5..9 and the rank shed)

## Measured throughput (this host, 8 GB cap)
- v1 cells: 8 ranks, ~584-633 s per cell (R002/R003/R004 measured).
- v2 cells: 6 ranks from now (7 ranks passed twice and OOMed three times: wave-2
  seed-mix variance; OOM-5..9 in the run log). Expect ~900 s x 7/6 ~= 1050 s per cell.
- Engine B cells: 7 ranks, unmeasured; first estimate ~1,800-2,200 s per cell
  (day loop ~75-150 s/seed x 100 seeds / 7); revise after the first B cell.
- Shed-retry: an OOM cell reruns immediately at one rank fewer (costs one failed
  attempt, ~2-4 min).

## Remaining rows (455 total)
- preparation: 36 rows, logged instantly (provided, read not built).
- v1/v2: 332 rows, 5 done -> ~327 to go (113 v1 + 127 v2 runnable now, minus done;
  92 switch-family rows blocked until the switch code lands: construction MH adds,
  stage_rates, build_order, haul_variant, food, levy, masons, demography,
  maintenance, extra_masonry).
- engine B: 87 rows, tables gate-passed (the lead), runner ready.

## Projection
- v1+v2 runnable: ~240 rows x ~13 min avg ~= 52 h.
- engine B: 87 rows x ~30 min ~= 44 h.
- Switch rows (~92): built and run progressively; worst case adds ~20 h.
- Two arms share the machine; Opus's pace is out of my hands.
- Estimate: last run finishes Mon 9 - Tue 10 Nov under measured throughput, a
  day-per-family of slack included. Previous estimate (Sun 15) still holds as the
  conservative bound.
