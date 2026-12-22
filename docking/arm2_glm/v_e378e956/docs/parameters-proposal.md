# Parameter proposal for sign-off (both models must run identical values)

Sent to the lead 2026-11-04. Each row: value, source with page (or ASSUMPTION), swept range
for the sensitivity analysis. ASSUMPTION rows are free parameters covered by the sweeps.

## Labour base (per tower)

| # | Parameter | Value | Source | Sweep |
|---|---|---|---|---|
| 1 | man-days, single tower | 3,600 | Webster 1991, Antiquity 65, p. 852, TABLE 1 (PUBLIC) | ±25% |
| 2 | man-days, bastioned nuraghe | 18,000 | Webster 1991, p. 852, TABLE 1 | ±25% |
| 3 | multi-tower interpolation | labour(towers) = 3,600 × towers^beta, beta = 0.85 (beta=1 linear hits 14,400 at 4 towers, inside Webster's 18,000 anchor) | ASSUMPTION anchored on Webster 1991 total | beta 0.7-1.0 |
| 4 | stage split quarry:dress:haul:build | 15:10:35:40 | ASSUMPTION pending page-level extraction from Webster 1991 rate paragraphs; haul share tied to measured haul distances | ±10 pp |
| 5 | man-hours per work-day | 8 | ASSUMPTION | 6-10 |

## Community (workforce)

| # | Parameter | Value | Source | Sweep |
|---|---|---|---|---|
| 6 | base workers per tower (adults) | 20 | Atzeni & Frau 2023, p. 326: >=20 adult men per average single-tower nuraghe (COPYRIGHTED) | 15-30 |
| 7 | scaling exponent | workers = W1 x towers^0.5 | ASSUMPTION; Webster 1996 (COPYRIGHTED): complex community ~75 total people -> ~30-40 adults at 4 towers implies ~0.5 | 0.35-0.7 |
| 8 | stochastic draw | lognormal(0, 0.25) per site per run | ASSUMPTION | sigma 0.1-0.4 |
| 9 | workforce = adults only | yes | the lead P175 | fixed |

## Transport

| # | Parameter | Value | Source | Sweep |
|---|---|---|---|---|
| 10 | drag speed (loaded) | 1.5 km flatm-equivalent per day per crew | ASSUMPTION; cross-checks: Atzeni & Frau 12 yr/tower at >=20 men; Heizer 1966 sledge cases (COPYRIGHTED, page pending) | 1-3 |
| 11 | crew per 450 kg block | 4 | ASSUMPTION (Djehutihetep scene ~3 men/ton, Heizer 1966) | 2-8 |
| 12 | loads per crew-day | 1 round trip per day | ASSUMPTION | 0.5-2 |
| 13 | min haul | 100 flatm | the lead (D-016) | fixed |
| 14 | boat speed (sea scenarios) | 4 km/h default | Hjortspring 4-5 kn (COPYRIGHTED, REPORTED-ONLY, N. European) | 3-6 |
| 15 | sea cutoff distance | 3 km from coast for boat use | ASSUMPTION | 1-10 |
| 16 | hoist threshold | landings only < 5 m asl; above -> pulley/h oist, +50% stage labour | the lead + ASSUMPTION | fixed + flagged |

## Time

| # | Parameter | Value | Source | Sweep |
|---|---|---|---|---|
| 17 | workdays per month | 24 | ASSUMPTION (5.5-day agricultural week) | 20-26 |
| 18 | season length | 6 months default | D-007 sweep 4/6/8/10 | sweep |
| 19 | low-anchor alternative | 40 work-days/yr/family | Webster 1996 restated chunk (libri_renzo:9dcf0da59c, COPYRIGHTED) | reported alongside |

## Cooperation (community-level only; the lead P328/P329: no individual learning)

| # | Parameter | Value | Source | Sweep |
|---|---|---|---|---|
| 20 | cooperation levels | none / pairwise / alliances+trust / pre-existing networks | brief §2.3 | per scenario |
| 21 | trust increment on reciprocated help | +1, request threshold 1 | ASSUMPTION | threshold 1-3 |
| 22 | help radius | nearest 5 communities | ASSUMPTION | 3-10 |
| 23 | pre-existing networks | small-world k=4 / scale-free m=2 / dense k=8 | ASSUMPTION (brief §2.3: vary size and reach) | variants |
| 24 | stage handoff | upstage communities quarry+haul to a midpoint, home builds | brief §2.3 example | on/off |

## Phasing & seeds

| # | Parameter | Value | Source | Sweep |
|---|---|---|---|---|
| 25 | phasing | 100% / 10% steps / 20% steps | brief §2.3 | per scenario |
| 26 | entry order | protonuraghe -> generico + non classificato -> complesso, random within group | D-009 (the lead) | fixed |
| 27 | seeds | 100 fixed seeds shared by all scenarios and models (the lead: "run it about 100 times", 2026-11-04; exceeds Heppenstall et al. 2012 ch. 10 pp. 182-185 >=30 guidance) | the lead | fixed |

## Provenance notes

- Webster 1991: PUBLIC; page 852 printed = visible in chunk.
- Atzeni & Frau 2023, Webster 1996/2001, Laner 1999, Heizer 1966: COPYRIGHTED (Catalogue),
  cited author/year/page, short quotes only.
- Hjortspring numbers: REPORTED-ONLY as a Mediterranean analogue (north European find).
- All ASSUMPTION rows: flagged in the report, covered by Sobol/Morris sweeps.
