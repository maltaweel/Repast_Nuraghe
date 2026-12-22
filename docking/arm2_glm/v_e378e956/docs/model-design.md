# Model design (working draft, v0.2 2026-11-04)

repast4py (Collier & Ozik 2022) ABM of nuraghe construction, whole island, MPI-parallel.
The model TESTS ideas from the literature; it does not claim which scenario happened
(framing: the agentic-ABM framework paper, 2026; papers-notes.md).

## Entities

- **Site** (7,167, the shared cross-model set): uid, location (verbatim), towers (TWR_N
  verbatim), tower-assumed flag, stone_set + Q_SRC (shared), haul_flatm + quarry cell
  (sourcing.py output), community id.
- **Community**: the workforce of one site. Size drawn per run: workers =
  max(1, round(W1 * towers^alpha * lognormal(0, sigma_w))), W1 = 20 adult workers per tower
  (Atzeni & Frau 2023, p. 326: >=20 adult men per average single-tower nuraghe, COPYRIGHTED),
  alpha = 0.5 default (ASSUMPTION: sublinear scaling; Webster 1996 complex community ~75
  total people ~ 30-40 adult workers at 4 towers implies alpha ~ 0.5), sigma_w swept.
  Adults only (the lead, P175).
- **Agents (workers)**: community members with a stage skill profile (quarry / haul / build).
  No individual-level learning (the lead, P328/P329: hold off). Community-level learning only.
- **Quarry cell** (30 m raster): from the shared lithology + STONE_RULE.md.
- **Networks**: cooperation/alliance edges between communities, per stage
  (cutting / hauling / building) + overall communication network.

## Chaîne opératoire (labour per tower, man-days)

Stage decomposition anchored on Webster 1991 (Antiquity 65, p. 852, PUBLIC):
single tower = 3,600 man-days; bastioned nuraghe = 18,000 man-days (TABLE 1).
Multi-tower sites: base per tower with a shared-work discount parameter (ASSUMPTION,
swept): labour(site) = towers^beta * 3,600 * (1 + complex_bonus), beta swept around 0.8-1.0.
Webster's 18,000 man-days for a bastioned nuraghe anchors the multi-tower total.

Stages (fractions to be pinned from Webster 1991's rate paragraphs at implementation):
1. Quarrying + splitting blocks (wooden bars; Webster 2001, COPYRIGHTED).
2. Dressing (minimal per Webster 1996: 'opportunistic use of materials, minimal dressing').
3. Hauling: flatm from the shared cost surface / drag rate (blocks of ~450 kg average,
   Webster 2001; sledge + man/ox power, tumplines; Heizer 1966 for heavy-transport
   organisation, COPYRIGHTED).
4. Lifting/setting courses: lever-wedge, ramps ~2 m, scalandrone (Laner 1999, COPYRIGHTED);
   building rate anchors Webster's 'm of wall per man-day' passage.

## Time conversion

- man-days -> man-hours at L_hours_per_day (ASSUMPTION 8 h, swept 6-10).
- Work season: L_season_months swept 4/6/8/10 (D-007); workdays/month = 24 (ASSUMPTION).
  Webster 1996 (restated chunk, libri_renzo:9dcf0da59c) models 40 work-days/yr/family on
  nuraghe work: reported as the low-anchor alternative.
- Calendar years per scenario = total man-days / (workforce per year * workdays per year),
  with phasing controlling the active site set per period.

## Transport

- Land: haul_flatm (shared 8-band anisotropic cost surface; D-015/D-016, min_haul 100).
  Loaded drag speed L_drag_km_day swept 1-3 km/day flat-equivalent (ASSUMPTION pending
  page-level Heizer 1966 extraction; Atzeni & Frau 2023 give 12 yr per tower with
  >=20 men as the cross-check).
- Crew per load: L_crew_per_block default 4 (450 kg block on sledge; ASSUMPTION, swept 2-8;
  Djehutihetep scene scales ~3 men/ton, Heizer 1966).
- Sea (scenario flag): sites within L_sea_cutoff of navigable water may receive stone by
  boat; boat speed swept 3-6 km/h (Hjortspring 4-5 kn, COPYRIGHTED, REPORTED-ONLY,
  N. European analogue); landfall only near sea level; hoist assumption above (the lead).
  People (labour) may also move by sea in sea scenarios.

## Cooperation (community-level only)

- Levels: none / pairwise / alliances-with-learning / pre-existing networks, per §2.3.
- Emergent alliances: communities evaluate their critical path (quarry vs haul vs build)
  and request help; help reciprocated -> trust accumulates; trust gates future requests.
  Learning = trust state per dyad (community-level, in scope).
- Pre-existing networks: exogenous graphs (small-world scale-free variants) over
  communities; vary density and reach; measured effect on total man-hours.
- Neighbour-stage handoff (from the brief): upstage communities quarry+haul closer, home
  community finishes: implemented as alliance task partitioning along the supply chain.

## Phasing (D-009)

100% at once; 10% steps; 20% steps. Entry order: protonuraghe -> generico + non
classificato -> complesso (scholarly chronology), random within group, fixed seed.
(The shared file's TYPE labels are the order key.)

## Seasons (D-007)

Season length enters only through calendar conversion; sweep in the realistic scenario;
if no effect on man-hours or years, fix one value with evidence and drop the sweep.

## Scenario register (initial; families §2.4)

| key | family | deltas |
|---|---|---|
| B0 | baseline | no cooperation, fixed crews, land only, 100% phasing, 6-month season |
| C1-C3 | cooperation | none / some / full + mixed non-cooperators |
| A1-A2 | emergent alliances | trust learning on/off |
| N1-N3 | pre-existing networks | density/reach variants |
| S1-S2 | sea access | on (stone+labour) / off |
| P10-P20 | phasing | 10% / 20% steps |
| T1-T4 | season length | 4/6/8/10 months |
| R | most realistic | best-supported option per step; reports networks, centrality, cooperation share |
| G1+ | literature gaps / wider literature | per Catalogue search + the lead's approval |

Every scenario: realism rating 1-5 (labelled judgement), seeds 1001-1010 (D-011),
per-site man-hours (avg/min/max) to shapefile + CSV, island totals, calendar years.

## Verification

- tests/ per mechanism (graph, sourcing, labour accounting, phasing, sea pathing).
- Identity test: new options off == previous outputs exactly.
- GPU: none (CPU-only container, D-012).
