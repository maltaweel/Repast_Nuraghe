# Nurnet RAG Catalogue — Literature Inventory for the Nuraghe Construction ABM

Date: 2026-11-04. Corpus: 133,823 eligible docs (10,782 excluded). Search via
the agent's literature-search tool (not published) (route 1; full corpus incl.
copyrighted) and `nurnet rag search_literature` (route 2; same corpus, tier public+nonpublic).
Copyright tag per doc: `public` (copyright=0) or `COPYRIGHTED` (copyright=1; cite author/year/title
+ short quote only). Chunks carry no page metadata, so page numbers below are only those visible
inside the excerpt text itself.

## (a) Supplied ABM works — present / absent

| Work | Verdict | Evidence |
|---|---|---|
| The agentic-ABM framework paper (2026) | ABSENT | Query for the paper (top-k 10): no such doc. Closest: a public Nurnet workshop transcript (June 2026) with the lead's remarks on a Nuragic ABM. Not a publication. |
| Heppenstall, Crooks, See & Batty 2012 (geosimulation/ABM intro) | ABSENT | Queries by title keywords and author names return IPCC model chapters and Carrero-Pazos 2023 only. |
| Gilbert 2020 (Agent-Based Models, QASS / agent-based intro) | ABSENT | No hit; only JASSS items appear inside the *bibliography* of `accademia_new:bd03c5fc6c`. |
| Macal & North (ABM tutorial, repast/Swarm) | ABSENT | No hit. |
| Collier & Ozik 2022 (repast4py, parallel ABM) | ABSENT | Queries "repast4py parallel agent-based" and "repast HPC high performance computing distributed simulation framework" return no repast docs (only unrelated radio-astronomy/glial-scar/ocean-forecast papers that share the word "parallel"). |

Only ABM-adjacent catalogue items:
- `accademia_new:bd03c5fc6c` — Carrero-Pazos 2023, "Arqueología computacional del territorio" (public). Computational-archaeology textbook; its bibliography cites JASSS 11(4) and Eve & Crema 2013 (Bronze Age settlement modelling). Closest thing to an ABM methods text in the catalogue.
- `scholar_2026_05_31:9ca43cc0be` — Verhagen 2018, "Spatial Analysis in Archaeology: Moving into New Territories" (public).
- `nurnet_net:34525414ce` — NURTIME 2025, "Ritorno al Futuro Nuragico. L'archeologia sperimentale entra nell'era digitale" (public, divulgative) — virtual agents walking a nuragic world.
- `libri_renzo:d81da7f588` — D'Andrea & Niccolucci 1999, Atti del I Workshop Nazionale di Archeologia Computazionale (COPYRIGHTED) — virtual ecosystems / artificial lives.

## (b) Core-rate literature found

### Labour / construction time (the key group)
- `accademia_edu:4ba45f074d` — **Webster 1991, "Monuments, mobilization and Nuragic organization"** (Antiquity; **public**). THE core source. Excerpt visible: printed p. 852, running text "One can arrive at rough estimates of expenditures in time and labour by..." (chunk truncates before the figures); opening abstract confirms "a detailed study of the craft and labour demands that the nuraghe towers ... would have made on their builders". Numbers live here but must be read from the full text.
- `libri_renzo:7fbcdd823d` and `libri_renzo:b799ba58a2` — Atzeni & Frau 2023 chapter (two ingestion copies; **COPYRIGHTED**). ACTUAL NUMBERS in excerpt (p. 326 visible): Webster's calc = 12 years, group of 10 families, at least 20 adult men, for an average single-tower nuraghe; complex nuraghi 25-30 years; >8000 nuraghi + 700 giants' tombs over the 600 years of Middle-Late Bronze => ~11.5 monocular/corridor nuraghi built per year, 1.1 tombs/yr, 1.86 complex nuraghi/yr; ~4160 people engaged per year across ~208 simultaneous building sites; with 250,000 working population that is ~1.66% of the workforce. Also sample stats: chamber diameters (n=170; 2.5-7.0 m; modal 4.2 and 4.6 m), surviving floors (n=130; 58% one, 38% two, 4% three), minimum first-floor cone diameter 8.3 m.
- `libri_renzo:9dcf0da59c` (also duplicate `libri_renzo:12abede541`) — "Quanto tempo occorreva per costruire un nuraghe?" (2023, divulgative post on Webster's calculation; **COPYRIGHTED**). ACTUAL NUMBERS: ~3000 blocks per nuraghe; 3600 work-days including quarrying, transport, dressing and placement; 40 labour-days per family per year => 12 years; ~40 builders; extrapolated to ~10,000 monuments with 400,000 inhabitants at the ~1200 BC peak.
- `libri_renzo:0cff6b797b` — Webster 1996, "A Prehistory of Sardinia 2300-500 BC" (**COPYRIGHTED**). Recaps the 1991b Marghine construction-cost study and its "two main findings"; social organization pp. 85-94 are the pages later authors cite (via `accademia_new:7786de118a`, Choltco 2009 thesis, public, which lists "Webster 1996, 87, 91-4", "85, 91", "92", "100-2, 133-4").
- `libri_renzo:7981272906` — Webster 2001, "Duos Nuraghes vol. 1: The Interpretive Archaeology", BAR IS 949 (**COPYRIGHTED**); `libri_renzo:14767629b0` is an internal Italian working translation keyed to the same page numbers. Settlement/demography context for the Marghine.
- `libri_renzo:68de3fc48c` — **Laner 1999, "Accabadora. Tecnologia delle costruzioni nuragiche"**, FrancoAngeli (**COPYRIGHTED**). Construction technology per se: excerpt shows ramp width ~2 m, the lever-wedge pair treated as a compound machine for moving large blocks, sledge transport (Assyrian relief comparison). Internal summary: `libri_renzo:88c62c40a1` — JaNur 2026, "riassunto delle tesi" (**COPYRIGHTED**, internal work doc) — wooden inclined ladder ("scalandrone") evidence at Corbos/Succoronis, helicoidal timber ramp debate (Manca vs Lilliu).
- `quaderni_caor:79e2da3678` — Puddu, Rodríguez Azogue, Rodríguez Gutiérrez 2015, Proyecto Nuraghe Candelargiu (public) — stratigraphic construction sequence of a nuraghe (phases of tower 1 etc.).
- `sdl:2f5e3b8bfa` — Moravetti, Melis, Foddai, Alba 2017, "La Sardegna nuragica. Storia e monumenti" (public) — tholos technique: builders "work off what is already built", added bodies not bonded to the central tower, no masonry continuity.
- `accademia_new:da22807f50` — Cappai & Pulina, "Le caratteristiche tecnico-costruttive delle tholoi nuragiche" (in the Moravetti et al. corpora; public) — plan tracing, foundations, hyperstatic structural behaviour.
- `nuraghe_2026_05_31:ea61eece01` — **Bortolussi, Dentoni, Levanti, Cara, Pinna, Grosso 2025, "A Study on the Stability and Construction Techniques of Nuragic Towers"** (public). NUMBERS: towers modelled as concentric rings of decreasing diameter/height (inner tholos circle, granular cavity circle, outer block circle); lateral pressure coefficient K ~0.3-0.5 if fill simply poured, >1 if compacted; vertical stress sigma_v = gamma·z. (Critical review of this paper by Laner: `blog_archeologianuragica:43ffd0a9b7`, public.)

### Transport (quarrying, hauling, lifting)
- `nurnet_workshop:ece07380e9` — **Heizer 1966, "Ancient Heavy Transport, Methods and Achievements", Science 153(3738): 821-830** (**COPYRIGHTED**). ACTUAL NUMBERS in excerpt: reference case "transporting a 1000-ton weight"; 217-ton Idolo de Coatlinchan; planked barges carrying two granite columns ~1 m diameter, 5 m long, ~100 tons each, lashed to sledges; Sennacherib's human-headed bull colossi at Nineveh. The classic cross-cultural rate/tonnage source.
- `scholar_2026_05_31:73364e38a3` — Santillo Frizell 1998, "Giants or Geniuses? Monumental Building at Mycenae" (public). NUMBERS: Assyrian colossi "forty to fifty tons" (citing Russell 1991:115); discussion of quarry-to-site logistics differences (Cyclopean masonry).
- `libri_renzo:68de3fc48c` + `libri_renzo:88c62c40a1` — Laner 1999 + JaNur summary (above): ramp geometry, lever+wedge, sledge; no numeric rate (m/day) visible in excerpts.
- `unica:cd7e6946ef` — Serra 2021, "Cave megalitiche della Sardegna" (public) — megalithic quarries, menhir extraction, Terrazzu valley alignment.
- `accademia_new:fc6985e4a4` (public; duplicate `libri_giorgio_valdes:073ecb2aed`, COPYRIGHTED) — Antona 2005, "Il complesso nuragico di Lu Brandali e i monumenti archeologici di Santa Teresa Gallura". Quarrying technique detail: blocks split from natural banks by wedges set into small sockets cut with punch and mallet along fracture lines, plus rows of small holes between wedge positions (channel-and-wedge extraction). Technique, not rates.
- `libri_giorgio_valdes:e2bbcdafe6` — Antona Ruju & Ferrarese Ceruti 1992, "Il nuraghe Albucciu e i monumenti di Arzachena" (**COPYRIGHTED**) — granite blocks medium/large, NOT chisel-dressed; dressing traces only on architrave and cantilever beams; terrace paved with river pebbles collected from the nearby Rio Bucchilalgu.
- `nurnet_workshop:afda8a6ffb` — Barresi 2016, "Lifting and transport by sea of great stone columns: 18th-19th c. methods as a clue to Roman marble transport" (public) — topical for sea haulage of columns; excerpt is front matter only.
- `accademia_new:fa3f12151d` — Bevan & Bloxam 2016, "Stonemasons and Craft Mobility in the Bronze Age Eastern Mediterranean" (public) — topical.
- `blog_pierluigimontalbano:e82f4b4bf2` — Montalbano 2013, "I solchi della treggia" (public) — cart-ruts/trackways; `blog_pierluigimontalbano:5e389a6833` (2015, "La storia del carro", public) — ox-drawn carts in Hittite/Assyrian art. Divulgative, no rates.
- NOTE: no experimental-archaeology measurement of Sardinian block transport (m per day, crew per block) surfaced in any excerpt.

### Population / demography
- `libri_renzo:e0950f470e` (duplicate `libri_renzo:26d4903925`) — Trenta 2020, "La Civiltà Nuragica" (**COPYRIGHTED**). ACTUAL NUMBERS: 30 individuals per family clan (5 families x ~6 persons) x 2400 domus de janas => ~72,000 inhabitants around 2000 BC; continues with nuraghe/village-based reasoning.
- `libri_renzo:ba008c1ab9` — Lilliu 2017, "La civiltà dei Sardi dal Paleolitico all'età dei nuraghi" (**COPYRIGHTED**). NUMBERS: fully-developed villages (Phase IV) count "from ten to sixty-plus" huts; destruction/rebuilding prevents finer household counts.
- Atzeni & Frau 2023 (`libri_renzo:7fbcdd823d` / `b799ba58a2`): 250,000 working-age population assumption; >8000 nuraghi, 700 giants' tombs.
- "Quanto tempo..." post (`libri_renzo:9dcf0da59c`): 400,000 inhabitants at maximum expansion ~1200 BC.
- `accademia_new:7786de118a` — Choltco 2009, "Foreign Influences and Consequences on the Nuragic Culture of Sardinia" (public, thesis) — pointer list of Webster 1996 pages (85-94, 100-2, 133-4) where social/demographic organization is treated.

### Boats / navigation speed
- `accademia_new:ee25f94530` — Bengtsson (n.d.) (**COPYRIGHTED**). ACTUAL NUMBERS (Hjortspring-boat reconstruction, citing Valbjørn 1999:56): capacity ~3 tons incl. ~600 kg ballast; crew 20-25; 5 knots in short bursts, average 4 knots over distance; ~40 nautical miles (74 km) radius on a calm day. CAVEAT: Bronze Age northern Europe, not Mediterranean.
- `tombe_giganti_2026_05_31:2d77b71e99` — Grantham 2022, "Contra Ricardo: On the Macroeconomics of Europe's Agrarian Age" (public). NUMBERS: 120-ton-displacement 5th-c. BC Greek wreck; pre-17th-c. ship size ceilings. Economic-history framing useful for labour/transport costs.
- `libri_renzo:ff137e5575` — "Élite marittime e scambi transmarini campaniformi (2500-1800 a.C.)" (2024, **COPYRIGHTED**) — earliest direct sail evidence ~2100 BC Levant; discusses diffusion of sailing (cites Broodbank 2001; Manning & Hulin 2005; Robb & Farr 2005; Safadi & Sturt 2019).
- `accademia_new:a16b622437` — Arnaud (n.d., **COPYRIGHTED**) — bibliography includes De Saint-Denis 1941 "La vitesse des navires anciens" and off-season sailing literature. No speed numbers visible in excerpt.
- `accademia_new:50819c3642` — Díaz-Guardamino, Bengtsson et al., "Boats on the rocks: Late prehistoric nautical iconography and landscape" (**COPYRIGHTED**) — Atlantic Bronze Age sail (Vendsyssel single-masted vessel c. 1550 BCE).
- `libri_renzo:6436ff7bab` — Depalmas 2000, "Le navicelle di bronzo della Sardegna nuragica" (**COPYRIGHTED**) — Nuragic bronze boat models; square sail inference; effectiveness limits.
- `tombe_giganti_2026_05_31:02fa6d2225` — Harding 2021, "Bronze Age Lives" (public) — Dover boat crew "twenty or more"; building skill implications.

### Seasons / agricultural calendar
- `condaghes:0b2331d737` — Rassu 2023, "Il nuraghe Santu Antine decodificato" (**COPYRIGHTED**) — monuments as time/season-tracking instruments; conceptual, no labour calendar numbers.
- `accademia_new:af3a16cb6b` (public; duplicate `libri_renzo_719:51b21c455b`) — Ucchesu, Peña-Chocarro, Sabato, Tanda 2014, "Bronze Age subsistence in Sardinia: cultivated plants and wild resources" — crop base from which a seasonal calendar could be built; no explicit labour calendar in excerpt.
- `libri_giorgio_valdes:40e0fefd69` — Manca Dell'Arca & Ortu 2000, "Agricoltura di Sardegna" (**COPYRIGHTED**) — 18th-c. Sardinian agrarian calendar (winds, weather signs, sowing/harvest windows). Ethnographic-historic proxy, not prehistoric.
- `accademia_new:3da807668e` — Fernández Mier 2013, agrarian archaeology of the NW Iberian peninsula (public) — topical.
- GAP: no dedicated prehistoric seasonality-of-labour source found.

### Block sizes / wall dimensions / typology & tower counts
- `libri_giorgio_valdes:0bf82fe833` — **Lilliu 2005, "I nuraghi. Torri preistoriche di Sardegna" pt. 1, pp. 1-297** (**COPYRIGHTED**). ACTUAL NUMBERS: block measures in the wall — 0.40 x 0.30 x 0.40 m; 0.60 x 0.35 x 0.40 m (x2); 0.80 x 0.60 x 0.40 m; 0.30 x 0.25 x 0.40 m; three dressed blocks supporting the base of a modern cross.
- `libri_renzo:0a2d1e0f09` — Moravetti, Melis, Foddai, Alba 2009, "Le fonti scritte del Neolitico" (**COPYRIGHTED**) — largest blocks (except lintels) set at the base as a plinth; smaller, often dressed stones toward the top of the tower.
- `nuraghe_2026_05_31:fd65de3a5b` — Tran, Barchiesi, Busonera, Yildizdag, Trivelloni, Turco 2025, "Physical digital twins for ancient stone masonry ... Sardinian nuraghi" (public). NUMBERS: base diameters up to 15 m for the largest buildings, ~10 m for tholoi/central towers of complex nuraghi; total height plausibly near 20 m; Santu Antine (Torralba) the tallest surviving.
- `nuraghe_2026_05_31:ea61eece01` — Bortolussi et al. 2025 (above): ring geometry + fill parameters.
- `libri_renzo:913e6f2c73` — Lilliu (ed. Contu) 2006, "Opere. Archeologia e storia" (**COPYRIGHTED**) — classification of "nuraghi plurimi o composti" by number of subsidiary towers.
- `libri_antonello:253de52b17` — Scintu 2003, "Le torri del cielo" (**COPYRIGHTED**) — trilobate addition tecnema; section dimensions (Oes Giave: 7.66 m / 14.46 m).
- `accademia_new:0db97e2576` and `accademia_new:895bbfc97d` — Nurnet's data (site building stone) (public, 2 vols/ingests) — per-monument inventory rows with typology and explicit tower counts (e.g. "Nuraghe su Nuraxi - Meana Sardo, Nuraghe complesso - 4 torri (trilobato)", coordinates, altitude, lithology). This is the catalogue's machine-readable tower-count inventory.
- `blog_sardegnaversounesco:ee223b9500` (public) — Nuraghe Biriola (Dualchi) footprint ~38 x 22 m; `blog_sardegnaversounesco:b649227021` / `4f55f8257d` (public) — Nuraghe Ponte (Dualchi) tower ~11.80 m diameter. Divulgative but numeric.
- Megalith-building cooperation context: `megalithic_2026_05_31:833563f0d7` — Agosto 2026, "Rethinking Megalithism as Heterotopia" (public, theoretical); `zenodo:9be40cb02a` — Albertazzi, Muti, Saggio 2021, "Islands in Dialogue (ISLANDIA)" (public) — ancient construction techniques required a high level of cooperation; `libri_renzo:b252929554` — Moravetti et al. 2009, "La Sardegna preistorica" (COPYRIGHTED) — symbolic value of monumentality.

## (c) Queries that returned nothing relevant (verbatim, for verifiable absence)

Each of these was run at top-k 5 (query 1 at top-k 10); all hits returned were off-topic or
generic, and none contained the named target work:

1. query for the framework paper — no such publication in the corpus; only workshop transcript + Amarna letters + IPCC noise.
2. `"agent-based modelling geospatial simulation introduction"` — no ABM textbook; IPCC chapters + Carrero-Pazos 2023.
3. `"repast4py parallel agent-based"` — no repast4py / Collier-Ozik doc at all.
4. `"Macal North agent-based modeling tutorial repast Swarm"` — no.
5. `"repast HPC high performance computing distributed simulation framework"` — no.
6. `"Heppenstall Crooks See geosimulation agent-based modelling urban"` — no.
7. `"Gilbert simulation social scientist agent based"` — no.
8. `"chaîne opératoire nuragica pietra cava lavorazione"` — no chaîne-opératoire study; quarrying info found only via follow-ups (Antona 2005; Serra 2021).
9. `"megalith transport sledge rope lever experiment"` — no experimental-transport-rate study; only Heizer 1966 (historic/ethnographic tonnages).
10. `"sperimentale trasporto pietra verifica archeologia sperimentale"` — no measured transport rates for Sardinia; divulgative blog posts + Roman column shipping.
11. `"stagionalità lavori agricoli calendario stagionale preistoria"` — no prehistoric seasonality-of-labour source; only calendrical-astronomy and 18th-c. agrarian calendar.
12. `"nave velocità navigazione età del bronzo mediterraneo"` — no Mediterranean BA sailing-speed measurement; navicelle iconography + generic items.
13. `"Bronze Age boat speed sailing Mediterranean"` — same gap; the only concrete knots figure is Atlantic (Hjortspring).
14. `"volo pietra blocco peso dimensioni nuraghe muraglia"` — no block-weight table; only block dimensions (Lilliu 2005) and monument dimensions (Tran et al. 2025).

The four genuinely empty veins (absence of the literature type, not just of a title):
- ABM methodology corpus (all five supplied works, plus any repast/Mesa/NetLogo methods text).
- Sardinian experimental archaeology measuring block transport/manhandling rates.
- Mediterranean Bronze Age sailing speeds (knots/day-distance) — closest is Atlantic data.
- Prehistoric seasonal labour calendar.

## (d) Recommended next reads (doc_ids the lead's model needs page numbers from)

1. `accademia_edu:4ba45f074d` — Webster 1991 (public). The primary labour-expenditure study. Excerpt confirms p. 852 carries the estimate method but the chunk cuts off before the figures; the full article (Antiquity 65, pp. ~847-856) must be read to extract man-days/crew size per tower class.
2. `libri_renzo:7fbcdd823d` (+ duplicate `libri_renzo:b799ba58a2`) — Atzeni & Frau 2023, ch. at p. 326 (COPYRIGHTED). Already yields, in-excerpt, Webster's 12 yr / 10 families / 20 men, 25-30 yr for complex nuraghi, 11.5 nuraghi/yr, ~4160 builders across ~208 sites, 250,000 workforce, 1.66%.
3. `libri_renzo:9dcf0da59c` (dup. `libri_renzo:12abede541`) — "Quanto tempo occorreva per costruire un nuraghe?" (COPYRIGHTED). One-stop statement of Webster's numbers: 3000 blocks, 3600 days, 40 days/family/yr, 40 builders, 400,000 population.
4. `nurnet_workshop:ece07380e9` — Heizer 1966, Science 153: 821-830 (COPYRIGHTED). Tonnages + hauling methods; the source to cite for heavy-transport physics/crews.
5. `libri_renzo:68de3fc48c` + `libri_renzo:88c62c40a1` — Laner 1999 and its JaNur thesis summary (COPYRIGHTED). Ramp width ~2 m, lever-wedge compound machine, sledge, scalandrone. Sardinia-specific construction technology.
6. `nuraghe_2026_05_31:fd65de3a5b` (Tran et al. 2025) and `nuraghe_2026_05_31:ea61eece01` (Bortolussi et al. 2025) — both public: dimensions (10-15 m base, ~20 m height) and a quantified ring/fill construction model (K = 0.3-0.5 poured, >1 compacted).
7. `libri_giorgio_valdes:0bf82fe833` — Lilliu 2005 pt. 1 (COPYRIGHTED): block dimensions 0.30-0.80 m class => block-mass priors.
8. `accademia_new:ee25f94530` — Bengtsson (COPYRIGHTED): 4-5 knots, 40 nm calm-day radius, crew 20-25 — the only concrete speed numbers; flag the Atlantic caveat when citing.
9. `libri_renzo:e0950f470e` — Trenta 2020 (COPYRIGHTED): ~72,000 inhabitants; and Atzeni & Frau's 250,000 workforce / 400,000 total for the upper bound.
10. `accademia_new:0db97e2576` (+ `accademia_new:895bbfc97d`) — Nurnet's data (site building stone) inventory (public): per-monument typology and tower counts, usable to sample tower-size distributions for the ABM.
11. `nurnet_workshop:3a02787cdf` — June 2026 workshop transcript (public): the lead's own Nuragic ABM discussion (alpha parameters, data-cleaning burden, missing super-centre question) — direct context for the lead's model.
