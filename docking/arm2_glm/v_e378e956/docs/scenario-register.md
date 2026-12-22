# Scenario register (§2.4 families; for the lead's sign-off before post-headline batches)

All scenarios are overrides of parameters_headline.yaml (headline = the canonical resolved
set, which includes sea transport at 2 kn and P10 phasing with cooperation on). Each keeps
seeds 1..100, the shared site set and the canonical sea/haul tables unless the scenario
itself changes them. Realism ratings (1-5, labelled judgement) are assigned per §4.6 with
the first results.

| key | family (§2.3/§2.4) | override of headline | question answered |
|---|---|---|---|
| H | headline (reference resolved set) | none | the reference run |
| B0 | baseline, cooperation off | cooperation.requests=false, trust=false, specialisation=false, imitation=false | is cooperation needed at all (man-hours vs H)? |
| B1 | baseline + sea off | B0 + sea options ignored (land trips only) | how much does sea save on its own? |
| C1 | cooperation levels: pairwise only | requests on, alliance/trust off | which cooperation forms give efficiencies? |
| C2 | + trust alliances (headline cooperation) | = H cooperation block | learned vs not learned |
| N1-N3 | pre-existing networks | exogenous small-world k=4 / scale-free m=2 / dense k=8 over communities; channel requests along them | do pre-existing networks speed building? |
| P20 | phasing 20% | phase_frac 0.2 | phasing sensitivity |
| P100 | phasing off | phase_frac 1.0 (all sites from the start) | the 100% scenario (§2.3) |
| T4/T6/T10 | season length | season_days 4/6/10 months equivalent | season sweep (§2.3); drop if no effect, with evidence |
| W1 | wider literature: tallowed rails everywhere (mu 0.1 on all hauls > 1 km) | already headline rule; W1 = rails on ALL routes | does the rails technology change island totals materially? |
| W2 | wider literature: oxen haulage (pull 300 kg/person land-wide) | pull_kg_per_person_short -> 300 | animal traction as an alternative organisation |
| G1+ | literature gaps (from Catalogue search; per the lead's approval) | tbd | unmodelled nuraghe-building ideas |

Key parameters swept per scenario in the sensitivity analysis (§4.3, Morris + Sobol over
the ASSUMPTION/FREE rows of parameters_headline.yaml): block_sigma, drag_speed_ms,
return_walk_ms, learning_rate, b (skill), beta1-beta3, R_m, alpha (residents scale),
season_days, phase_frac.
