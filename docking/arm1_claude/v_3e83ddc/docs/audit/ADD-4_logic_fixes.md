# Spec addendum 4 (from the lead, 2026-11-05), verbatim

Spec addendum 4, decided by the user today: logic fixes for every code. Implement each with its own regression test in this round, together with addenda 1-3 and the stone rule; new sea tables follow from us (sea_sets_v16 and sea_sets_v16_haul10). Post confirm/rebut per item (L1-L5, S1-S4) and hold the checkpoint set until the new sea tables are gated.

# Spec addendum 4, 5 Nov 2026: logic fixes

Decided by the lead, 5 Nov 2026. Applies to all codes and every row unless a row sets the quantity itself. Together with addenda 1-3 and the on-outcrop stone rule (the stone set actually quarried), this is the rule set of the clean runs.

## L1. Rails are a choice with a cost (replaces the 1 km threshold)
- Every site, at any distance, takes the cheaper of two haul rules for its route: dry ground (mu 0.38, `f_person_kgf/0.38` kg per person) or rails (mu 0.1, 300 kg per person) **plus a rail-laying cost**.
- New parameter `rail_lay_mh_per_m` = 2.0 man-hours per metre of real route length, paid once per site route (not per trip, not per tower), shared over the site's towers in equal parts, booked to transport. ASSUMPTION (no literature value; to be tested in sensitivity).
- "Cheaper" = total transport man-hours of the site's towers on that route (all trips, plus the laying cost for rails), computed once per site on its cheapest face (face 0) before the run. The chosen rule then applies to every face and every leg of the site, as before.
- `long_min_haul_m` (1,000 m) is no longer a threshold for rails. The near-site rule (addendum 1) keeps its own 1,000 m test on the site's dry-ground (mu 0.38) route to face 0.

## L2. Quarrying: bedrock everywhere, no loose stone
- Decided by the lead: assume no loose stones.
- Every site, on or off its outcrop, quarries by cutting bedrock along joints at 11.1 ph/m3, times hardness, at whichever face it uses. The scree / loose-block rate (2.0 ph/m3) is not used in the clean runs, unless a row sets it.
- On-outcrop status still sets the 15 m haul and the stone set (addendum 2 and the stone rule); it no longer changes the quarrying technique.

## L3. Loading per tonne, independent of the drag crew
- Load + unload labour = `load_ph_per_t` x tonnes moved on the trip, with `load_ph_per_t` = 1.2 person-hours per tonne (the value of the C3 haul profile), half of it on a relay leg. It no longer depends on crew size or friction.
- The trip-time formula keeps the drag and walk terms per crew; the fixed `load_unload_h` per crew member is removed (set to 0) wherever L3 applies. Rows that set their own loading keep it.

## L4. Sea routes priced the way they are charged
- The choice between a land face and a sea face is made on the same cost the model charges: crews at the site's own rule for land legs, boat-leg crews as specified, loading per L3, and the rails/dry choice of L1 applied to each land leg by its own length.
- Sea tables are rebuilt with this rule (we send new sets).

## L5. Island years: a robust measure beside it
- No rule change to cohort starts. Every run also reports `island_years_p95`: the sum over cohorts of the 95th-percentile site finish (in seasons from the cohort start), next to the existing island years.

## Smaller fixes
- **S1 Relay share:** report relays actually made (hand-offs executed) as `relay_share_made`, and relays chosen as `relay_share_chosen`; the old `relay_share_towers` is renamed accordingly.
- **S2 Levy budget:** the levied days per community per year may not exceed `days`; the excess carries to the next season. The check uses work actually booked in the season.
- **S3 Population ceiling:** the 300,000 ceiling is checked against all residents of communities that exist at that time (started or waiting), not the active cohort only; rows that exceed it report `ceiling_binding: true` and apply the redraw rule as written.
- **S4 Spec text:** every literal 100 m minimum in PARAMETERS.md and SCENARIOS.md reads `min_haul_flatm` (15), including PM:141, PM:160, SC:125, 565, 602, 614, 855, 872 (field-clearance stone, sea face crews, trip formula).
