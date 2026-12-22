# MODEL_CHOICES_B: engine B (day-based model, `model_b/`)

Points where SCENARIOS.md section 19/20/22 leaves room, or where it meets another source, as implemented in
`model_b/`. B08 and B15 are superseded by B26 and B27 (D056, audit OP085). Each entry quotes the SCENARIOS.md line, gives the choice, the alternative and why. Decided by the agent
(D050); open to the lead's review. Engine B never imports `model/` (helpers copied, so concurrent edits of engine A
cannot change it); it reads `scripts/compute_haul.py` / `prep_common.py` only in the preprocessing `model_b/prep_haul.py`.

## B01 · The headline's phasing is not inherited
- **Line:** 19.1 "All sites start on day 1." vs section 1 "Each row of the run list is written as overrides of
  `parameters_headline.yaml` (the headline: phased construction in 10% cohorts". R385 sets `time.phase_frac=0.1`
  explicitly.
- **Choice:** engine B is unphased unless the row itself sets `time.phase_frac` (R384 0.2, R385 0.1).
- **Alternative:** inherit phase_frac 0.1 for every engine-B row (then 19.1's "all sites start on day 1" and R385's
  explicit key would be meaningless). **Contradiction recorded.**

## B02 · The headline's sea speed is not inherited
- **Line:** section 1 "Empty means the row has no sea transport"; sea_sets/README.md "The same holds for day-based
  rows that do not set `sea.sea_kn`."
- **Choice:** sea only on rows that set `sea.sea_kn` (R072, R193, R214, R215, R217), from the row's `sea_tables` file.

## B03 · Chunk divisor = the literal 450
- **Line:** 19.3 "Median, min and max are x mf. The chunk divisor uses the unscaled 450."
- **Choice:** chunks of `int(target_kg / 450) + 16` for every row, including the `stone.block_median_kg` 300 / 1000
  parameter ends (constant `daybased.chunk_divisor_kg`).
- **Alternative:** divide by `stone.block_median_kg` (unscaled). Only the stream position of the later draws
  (patchwork, cooperation vector) differs, not their distribution.

## B04 · Working-hour clock
- **Line:** 19.1 "Within a day, work is event-driven on a clock t in [0, H]. A trip running past H carries into the
  next morning."
- **Choice:** one continuous clock in working hours (nights removed); pool work also carries over. A site finishing at
  T (hours since day 1 start) finishes on day ceil(T/H); `days` = finish day - start day + 1; `elapsed_h` = T - T0.
  Consequence: `time.hours_per_day` changes `days` (and help timing), not `elapsed_h` or MH (as 19.5 says for the pool).

## B05 · A household haul charges the whole household
- **Line:** 19.4 "That household drags it with all its members." / "Transport MH = crew x trip."
- **Choice:** crew = all members of the household (they are all busy for the trip); cooperators: c = ceil(m/pull).
- **Alternative:** charge ceil(m/pull) and leave the other members free (contradicts "with all its members").

## B06 · Patchwork draw
- **Line:** 19.4 "the whole site has p = 1 with probability 0.5, else 0"; 19.2 "(patchwork only) one random()".
- **Choice:** p = 1 if random() < site_coop_prob, else 0.

## B07 · Base haul row = site_haul.csv
- **Line:** 19.6 "haul_flatm is the least drag cost ... from the cheapest allowed outcrop; haul_m is that path's real length."
- **Choice:** `data/processed/site_haul.csv` haul_raw_flatm (the UNFLOORED cost; D057 / B29: not haul_flatm, which is
  floored at 100), source_class, flag (on_own_outcrop) and path_len_m; at the two
  D024 override sites (on their granite outcrop) length 0. Checked against the reference's land haul in the provided
  sea tables (`land_haul_flatm`, `land_haul_m`): cost identical at 7,167/7,167 sites, length within 13 m at all but 2
  (equal-cost path ties). The face table's rank-0 L_m differs from the reference at 35 sites (equal-cost paths of the
  reverse search), so it is not used for the base row.

## B08 · mu 0.38 / 0.1 / 0.05 / 0.5 rows = the base route re-priced — SUPERSEDED by B26 (D056, audit OP085 B1)
- Kept for the record (release_r3 still reads these tables); the main tree uses B26.
- **Line:** 19.6 "mu0.1, mu0.38 | the same on those rasters"; "mu0.05, mu0.5 | the same on `..._mu005_...tif` and `..._mu05_...tif`".
- **Choice:** the cheapest mu-0.3 route re-priced on the raster of that mu: C038 / C01 of the approved face table
  (rank 0, lead-checked against the reference, D046) and, for 0.05 / 0.5, the stored route moves
  (`data/processed/site_routes.npz`) priced on the provided rasters (`data/processed/engineb/haul_hybrid_mu005.csv`,
  `_mu05.csv`; the same re-pricing reproduces C038 exactly at every site, tested). Route length = that route's L_m.
- **Alternative:** a new least-cost search on each raster (can pick another outcrop and path). **Contradiction
  recorded:** "least drag cost" read literally at mu 0.05 would be a new search; the parameter file's
  `kbest_route_note` ("routes are found at mu 0.3; the site's own mu re-prices the same moves") and the approved
  tables favour re-pricing.

## B09 · buildstone rows
- **Line:** 19.6 "buildstone | every lithology class with BUILDSTONE = 1 (...), mu 0.3"; "buildstone_mu0.1 | the same at mu 0.1".
- **Choice:** reverse Dijkstra of `prep_faces.land_search` (same heap keys and relaxation order) on the mu 0.3
  raster from the snapped site cell to the first settled cell of any BUILDSTONE = 1 class (cell-centre
  rasterisation, as the face table); ties: class alphabetical, then cell index. The mu 0.1 row is its own search on
  the mu 0.1 raster (B26, D056; it re-priced the mu 0.3 route before). D024 override sites stay on their granite outcrop. The kernel reproduces the face table's rank-0 cost,
  length and class at 287/287 sampled sites with their own stone sets.

## B10 · complexfar rows
- **Line:** 19.6 "sites with TWR_N >= 3 take the cheapest outcrop cell of their own stone set at least 3,000 m away
  in straight line (reverse Dijkstra on mu 0.3); they are then off-outcrop. Other sites keep the base row."
- **Choice:** own stone set = `site_stone_sets.csv`; 3,000 m from the site point to the cell centre; same kernel as
  B09; 477 sites; on_outcrop false for them; every other site uses the B07 row (stored unfloored since D057 / B29).

## B11 · Realistic rules
- **Line:** 19.6 "Take the mu 0.38 table row. Replace it by the long-route row (mu 0.1 for `realistic`; mu 0.3 with
  oxen for `realistic_oxen`) when the mu 0.38 route length exceeds 1,000 m."
- **Choice (updated D056):** the mu 0.38 row is the B26 least-cost row (`haul_lcp_mu038`); long = its length L >
  `transport.long_min_haul_m`; realistic: long sites take the B26 mu 0.1 row (`haul_lcp_mu01`); realistic_oxen: long
  sites take the B07 row at mu 0.3 drawn by oxen; short sites are sledged at mu 0.38 (78.95 kg/person), no oxen.
  Cost, length, density class and on-outcrop flag (quarry joints_low / scree, SC:881 "from the chosen row") are all
  taken from the chosen row (before D056 the class and flag came from the base row; identical under re-pricing).
- **On-outcrop (audit OP085 B4, rebutted):** every engine-B row uses the approved rule (STONE_RULE.md rule 3,
  compute_haul.py `on_own_outcrop`): the site's snapped cell is an outcrop cell (cell centre covered) of its own set.
  NID9220200 (Q_SRC recorded_unreachable_fallback): its cell is acid volcanic, in its set ->
  on-outcrop (joints_low). The provided sea table says `on_outcrop = False` at haul 0 from that same cell; SC:881
  names the chosen haul row, not the sea table (R055/R204 have no sea), so the reference's flag is a recorded
  difference (1 of 7,167 sites), not followed.

## B12 · Sea sites
- **Line:** 19.6 "sites whose sea-table mode is sea use the sea trip of section 6. Their pool gets (0.37/0.9) x hoist
  height per piece"; 19.3 "On a sea site, a block is also cut so that no piece exceeds 2,000 kg."
- **Choice:** trip = `sea_trip_h` of the row's sea table (= the section-6 formula on mode = sea rows, D037); crews at
  the 19.6 pull of the scenario's mu (`pull_kg_per_person` at mu 0.3, else f_person_kgf/mu; D056, audit OP085 B7:
  19.6 "Pull" has no sea exception; every sea row has mu 0.3, so no row changes); hoist = lever_ph_per_block_course / course_height_m x
  hoist_m x pieces (hoist_m is 0 at every sea site of the provided 2/4/5/6 kn tables).

## B13 · Inter-site help timing
- **Line:** 19.4 "When a site finishes, its cooperators (and helpers it absorbed earlier) go to the nearest started,
  unfinished site within 10,000 m ... They join next morning as free cooperators."
- **Choice:** settled at the end of each day: the sites that finished that day, in site-index order, each send
  their group to the nearest started site not finished by the end of that day (ties: site index); the group joins
  at the start of the next day. Phased: only the current cohort is started. A site that receives helpers is
  re-simulated from its start with the joins (deterministic, so its earlier history is unchanged). Helpers do not
  re-split blocks (maxcrew is fixed when the blocks are cut). `n_helpers` counts every person-arrival.

## B14 · MH accounting
- **Line:** 22 "mh_total (= builders x elapsed_h + helper hours + walk), mh_transport, mh_other (= pool target),
  mh_idle, mh_help".
- **Choice:** helper hours = sum over joins of persons x (finish - join time); mh_help = helper hours + walk MH;
  mh_idle = builders x elapsed_h + helper hours - mh_transport - mh_other (hours present but not hauling or on the
  pool; round-off below 1e-6 MH written as 0). So mh_total = mh_transport + mh_other + mh_idle + walk.

## B15 · Sea-aware help distance — SUPERSEDED by B27 (D056, audit OP085 B2)
- **Line:** 19.4 "within 10,000 m (straight line; sea-aware distance when sea is on)"; 19.4 walk MH = "helpers x distance / speed".
- **Choice:** distance = min(straight line, t_sea_h x return_walk_ms x 3600) using the `kind = site` rows of the
  row's `people_sea<kn>kn.csv.gz` (either direction); the 10 km test and the nearest choice use that distance.
  Straight-line pairs come from `data/processed/site_neighbours.parquet` (built to 10 km).

## B16 · Fine dressing at one tower
- **Line:** 19.5 "`fine` (TWR_N >= 2) -> dr + outer cone face x 0.5 m x TWR_N x (131.2 - 40.95)".
- **Choice:** a 1-tower site under lit.dress=fine keeps Webster dressing dr (no facade extra). Alternative: 0.

## B17 · Learning
- **Line:** 19.5 "q, dr, build and lift x mean over i = 0 ... TWR_N - 1 of 0.85^i".
- **Choice:** applied to the per-piece lever / stair lift and the ramp too; split cuts and hoist are not discounted.
- **Superseded by addendum k (SP-22, OP273):** lift is undiscounted everywhere (as engine A); the factor applies to
  q, dr and build only (model_b/haul.py:stage_terms). Rows affected: R055 (realistic), R067 (lit_S8_learning),
  R204 (realistic_oxen).

## B18 · Density and hardness class
- **Line:** 19.5 "`daybased.lit.density=true`: q and dr x hardness; block mass factor mf = density/2386."
- **Choice:** the class of the site's haul row; classes without a value in `stone.density_kg_m3` / `hardness`
  (e.g. acid volcanic, dyke) keep 2,386 kg/m3 and hardness 1 (the parameter file's rule).

## B19 · Webster classes
- **Line:** 19.5 "Webster's class totals replace the per-tower values (1 tower: 1,350 t, md 500/1300/700; 2-3
  towers: 3,100 t, ...)".
- **Choice:** class totals (not x TWR_N) for q, dr, build and the block target; volume = class tonnes x 1000 / 2386;
  builders still from TWR_N.

## B20 · Which runs write the literature columns
- **Line:** 22 "literature runs: mh_quarry, mh_dress, mh_build, mh_lift, ox_h".
- **Choice:** family `daybased_literature` or any `daybased.lit*` key (lit_webster, R057, has no key).

## B21 · Blocks, pieces, towers
- **Line:** 19.3 "Blocks: as in 3.3" (3.3 also assigns blocks to towers).
- **Choice:** n_blocks = blocks before splitting; stone_kg = their mass; the per-piece lift uses pieces after
  splitting. Tower assignment is not computed: nothing in engine B uses it.

## B22 · Safety stop
- **Line:** 19.1 "Safety stop: 20,000 days (x number of cohorts when phased)."
- **Choice:** global limit 20,000 x cohorts x H working hours from day 1; unfinished sites get NaN days / MH totals
  and island_days is null. Never reached in the smoke runs.

## B23 · `daybased.lit.dress=none`
- **Line:** section 1 "`none` means null or off"; 19.5 "`daybased.lit.dress=none` -> 0".
- **Choice:** a null value of a `daybased.lit.*` key is read as the string `none` (dress none = 0).

## B24 · Oxen
- **Line:** 19.6 "each block is drawn by 2 men and the fewest yokes y with y x 2 x 515 N x eff[min(y,3) - 1] >= m x
  9.81 x 0.3 ... Speed 0.75 m/s out and back ... Ox hours (2 x yokes x trip)".
- **Choice:** 2-man crews dispatched like any crew; trip = max(C,100)/0.75 + max(L,100)/0.75 (s -> h) +
  load_unload_h; the friction in the yoke rule is the row's mu (0.3 in both oxen rows); ox_h = sum 2 x y x trip.

## B25 · Phase cohorts
- **Line:** 19.1 "cohorts `default_rng([seed, 4242]).permutation(N)` cut at `floor(j·N/k)`; the next cohort starts
  the day after the last site of the current cohort finishes."
- **Choice:** k = round(1/frac), each cohort sorted by site index (section 5); start day of cohort j+1 = max finish
  day of cohort j + 1. Island days = max(start_day + days - 1).

## Not decided by SCENARIOS.md, reproduced as the spec says
- Streams draw for draw (CHECK.md 4.15 leaves it open): U, blocks (whole chunks consumed), patchwork random(),
  random(B) on `default_rng([seed, uid_int])`; cohorts on `default_rng([seed, 4242])`. The cooperation vector is
  drawn even when p is 0 or 1.

## B26 · mu 0.38 / 0.1 / 0.05 / 0.5 and buildstone_mu0.1 rows = a least-cost search on each raster (D056)
- **Line:** 19.6 SC:855 "haul_flatm is the least drag cost (flat-metre equivalents) from the cheapest allowed outcrop;
  haul_m is that path's real length"; SC:864 "mu0.1, mu0.38 | the same on those rasters"; SC:865 "mu0.05, mu0.5 | the
  same on `..._mu005_...tif` and `..._mu05_...tif`"; SC:867 "buildstone_mu0.1 | the same at mu 0.1".
- **Choice:** `model_b/prep_haul.py lcp_tables`: the B09 reverse Dijkstra (`rsearch`, = prep_faces.land_search's
  heap keys and relaxation order) run on the provided raster of that mu (mu 0.38 / 0.1 from
  `data/inputs/costsurface_mu/`, 0.05 / 0.5 from `data/inputs/extra/`; no raster derived), from the snapped site cell
  (mu 0.3 grid, as site_haul.csv) to the first settled outcrop cell of the site's `site_stone_sets.csv` set
  (`buildstone`: every BUILDSTONE = 1 class), cell-centre outcrop cells; ties class alphabetical, then cell index.
  C = least cost on that raster, L = that path's length, class and on-outcrop of that row; D024 overrides on their
  granite outcrop. Files `data/processed/engineb/haul_lcp_{mu038,mu01,mu005,mu05,buildstone_mu01}.csv` (+ sha256
  sidecars; new names so release_r3's tables stay unchanged). Check: the same kernel at mu 0.3 reproduces
  site_haul.csv at 7,167/7,167 sites (cost, class, on-outcrop; length within 13 m at all but 23 equal-cost ties).
- **Effect vs the re-priced rows (sites of 7,167; cost changed = all lower):** mu 0.38: cost 1,301, length (> 1 m)
  320, class 16; mu 0.1: 1,746 / 1,334 / 54; mu 0.05: 1,932 / 1,715 / 114; mu 0.5: 1,392 / 452 / 27;
  buildstone_mu0.1: 1,069 / 709 / 73. On-outcrop: 0 changes. Realistic long-route sites (mu 0.38 L > 1,000 m):
  793 -> 786.
- **Contradiction recorded (resolved):** the parameter file's `kbest_route_note` (routes found at mu 0.3 and
  re-priced) concerns engine A's k-best faces; 19.6 defines engine B's tables per raster.

## B27 · Help radius = straight line; sea-aware distance per direction (D056)
- **Line:** 19.4 SC:816 "go to the nearest started, unfinished site within 10,000 m (straight line; sea-aware distance
  when sea is on)"; SC:817 walk MH = "helpers x distance / speed".
- **Choice:** candidates of a finished site i = sites within 10,000 m of i in straight line
  (`site_neighbours.parquet`), never more. With sea on, d(i -> j) = min(straight line, t_sea_h x return_walk_ms x 3600)
  using only the people-table row src_UID = i, tgt_UID = j (the direction the helpers travel); d orders the
  candidates (ties: site index) and prices the walk. Before: pairs within 10 km by sea but beyond it in straight
  line were added, and the shorter direction was used both ways (R214: 1,364 of 1,040,640 directed candidates
  dropped; the nearest candidate changes at no site, seed-1 island MH unchanged to 4 digits).

## B28 · Ramp earth density = section-2 key (D056, audit OP085 B7)
- **Line:** section 2 SC:72 "`ramp.earth_density_kg_m3` | number | Earth density of the ramp rule (section 14.3;
  default 1600)"; 19.5 SC:850 "at the earth cost of 14.3".
- **Choice:** engine B resolves a top-level `ramp` section (model_b/constants.yaml, default 1600; the headline value
  if it ever has one) so a row can set `ramp.earth_density_kg_m3`; `daybased.ramp` keeps only the geometry and
  the other 14.3 constants. No current engine-B row sets it (lit_HIGH R078 uses 1600: unchanged).

## B29 · Minimum haul = the resolved transport.min_haul_flatm, default 15 (ADD-2; D057)
- **Line:** SPEC ADDENDUM 2 (supervisor, 2026-11-05 12:15): "`min_haul_flatm` 100 → 15 (flat-m and m) in EVERY run:
  the haul of a site on its outcrop and the floor of every whole route, in both the flat-m and the real-m term. Rows
  that set their own min_haul_flatm keep their own value." 19.6 trip: `max(haul_flatm,100)/drag_speed_ms/3600 +
  max(haul_m,100)/return_walk_ms/3600 + load_unload_h`; 19.6 onsite "the 100 m minimum then applies to both terms".
- **Choice:** the 100 of 19.6 is read as `transport.min_haul_flatm`. Engine B's default is set by an addenda layer in
  model_b/constants.yaml (`addenda: ADD-2: transport.min_haul_flatm: 15`), applied by params.resolve over the
  headline (which still says 100; not edited) and BEFORE the row overrides, so a row's own value wins (R272 200,
  R274 210, R399 300). The applied addenda are recorded in the resolved params (`addenda`), so every engine-B run
  signature changes. The floor is applied in one place only, the trip of haul.site_specs (drag and oxen trips, both
  terms): on-outcrop sites (C = L = 0), onsite, and sites without a reachable outcrop (C = L = 0: the local quarry
  at the minimum haul, headline `unreachable_policy`). The tables hold unfloored costs: the base row reads
  site_haul.csv `haul_raw_flatm` (D024 overrides 0), and haul_complexfar's base rows were rebuilt unfloored
  (data/processed/engineb/TABLE_HASHES_ADD2.md). min_haul_flatm is validated as a number ≥ 0.
- **Not changed:** the provided sea tables (data/inputs/sea_sets/) were built by the reference at 100; their
  sea_trip_h (sea-mode sites) and people tables still carry that floor until the 15-floor sets arrive.
- **Effect:** checked on one seed of R056 (the numbers are in the run records, not in this file).
  With the row value 100 the run is identical to the pre-ADD-2 run, site for site.

## B30 · ADD-4 logic fixes L1-L3 behind flags, default OFF (supervisor scope 14:16)
- **Line:** docs/audit/ADD-4_logic_fixes.md L1-L4; scope change: each behind its own flag, default OFF = engine B
  exactly as before ADD-4; a row override `add4.<flag>=true` turns one on.
- **Choice:** model_b/constants.yaml `addenda: add4:` {rails_cost_choice, bedrock_everywhere, load_per_tonne,
  sea_priced_as_charged} (all false) -> resolved section `add4` (params.resolve; validated: exactly these four
  booleans); parameters `addenda: ADD-4:` transport.rail_lay_mh_per_m 2.0, transport.load_ph_per_t 1.2 (new keys,
  act only when their flag is on). L1 (realistic only): rails iff expected transport MH on the mu 0.1 row + 2.0 x
  max(L_rails, min_haul_flatm) < that on the mu 0.38 row; expectation = tonnes x 1000 / E[m] x E[ceil(m mf/pull)] x
  trip + loading, block law from 200,000 draws of default_rng(0) (as the sea-table builder, SC:923); laying is done
  by all B builders before the first trip (start + lay/B) and booked to mh_transport. realistic_oxen keeps the
  1,000 m threshold (no rails). L2: lit_rules quarry joints_low on and off the outcrop. L3: load MH = 1.2 x piece
  tonnes, done by the dragging crew (trip + load/people), load_unload_h -> 0 unless the row sets it. L4: no effect
  (no sea-face choice in engine B). Response: docs/audit/ADD4_response_engineB.md.
