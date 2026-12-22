# Core rates from the literature (working notes; each entry needs page confirmation at implementation time)

All from the Nurnet RAG literature Catalogue, accessed 2026-11-04. Copyright tags noted.
"page visible" = the printed page number appeared in the retrieved chunk text.

## Labour totals per building (Webster 1991, Antiquity 65, PUBLIC, doc accademia_edu:4ba45f074d, printed p. 852 visible)
- Single-tower nuraghe: **3600 man-days**; bastioned (multi-tower) nuraghe: **18,000 man-days** (TABLE 1).
- Average two-storey single-tower Marghine nuraghe ≈ **3000 blocks**, sizes from ~1 m³ to <0.06 m³,
  median 75×50×50 cm = **0.19 m³**.
- Building rate cited as "m of wall per man-day" incl. setting-up, re-chipping, breaks
  (exact figure to be re-extracted at implementation; chunk boundary cut the number).

## Block weights and quarrying (Webster 2001, Duos Nuraghes vol. 1, COPYRIGHTED, doc libri_renzo:7981272906)
- Classic tower ≈ **3000 boulders averaging ~0.75 m³**, **~450 kg each** in dense basalt;
  tower A (larger) max ~6000 boulders; ≈4500 m² of shallow stone needed.
- Detachment with wooden bars; transport by **sledges with man- or ox-powered tumplines**,
  still used in Sardinia (ethnographic anchor).
- NOTE: 0.75 m³ average here vs 0.19 m³ median in Webster 1991: an order-of-magnitude tension
  to record and handle in scenario design (median vs mean of a skewed size distribution).

## Island-scale build rates (Atzeni & Frau 2023, COPYRIGHTED, docs libri_renzo:7fbcdd823d / b799ba58a2, p. 326)
- Average single-tower nuraghe: **12 years, 10 families, ≥20 adult men**.
- Complex nuraghi: **25–30 years**.
- Over ~600 years: ~11.5 nuraghi/yr + ~1.1 giant tombs/yr + ~1.86 complexes/yr
  (>8000 nuraghi, ~700 tombs); ~4160 builders across ~208 contemporary sites;
  workforce ~250,000 = 1.66% of population.
- Chamber diameters: n=170, modal 4.2 / 4.6 m; floor counts n=130.

## Community size (Webster 1996, A Prehistory of Sardinia, COPYRIGHTED, doc libri_renzo:0cff6b797b)
- Class II (complex) nuraghi with villages of ~40 huts → populations of **~75 people** per
  complex-nuraghe community; complexes functioned as domestic residential structures
  (list of excavated sites in chunk).

## Dimensions and statics (Tran et al. 2025, PUBLIC, doc nuraghe_2026_05_31:fd65de3a5b, printed p. 802 visible)
- Base diameter up to ~15 m (most imposing), ~10 m for tholoi/central towers of complexes;
  towers could rise to **~20 m**; tallest surviving (Santu Antine) 18 m; wall inclination ~10°.

## Construction technology (Laner 1999, COPYRIGHTED, doc libri_renzo:68de3fc48c)
- Ramp width ~2 m; lever-wedge compound machine; sledge; wooden "scalandrone" (rolling beam).

## Heavy-transport benchmarks (Heizer 1966, Science 153:821-830, COPYRIGHTED, doc nurnet_workshop:ece07380e9)
- 100-ton columns on barges; 217-ton monolith; 1000-ton benchmark figures for
  megalith transport organisation (non-Sardinian, wider-literature anchor).

## Others found
- Lilliu 2005: block dimension classes 0.30–0.80 m (doc libri_giorgio_valdes:0bf82fe833).
- Fill coefficient K = 0.3–0.5 (poured) / >1 (compacted) (doc nuraghe_2026_05_31:ea61eece01, public).
- Hjortspring boat: 4–5 knots, 40 nm radius, crew 20–25 (doc accademia_new:ee25f94530,
  COPYRIGHTED; Atlantic/Scandinavian caveat — REPORTED-ONLY risk for Mediterranean use).
- ~72,000 inhabitants ~2000 BC (doc libri_renzo:e0950f470e).
- Ialongo 2018, Crisis and Recovery: cost of sustainable development in Nuragic Sardinia
  (PUBLIC, doc accademia_edu:644e3302b5) — to read for island population/labour economics.

## Gaps (documented with verbatim queries in docs/lit-inventory.md §c)
- No Sardinian experimental-archaeology transport-rate measurements (m/day, crew per block).
- No Mediterranean Bronze Age sailing-speed source in the catalogue (Hjortspring is N. European).
- No prehistoric seasonal-labour calendar source.
- All five ABM background works the lead supplied are absent (workshop transcript only:
  nurnet_workshop:3a02787cdf, public, with the lead's own Day-3 verbatims).
