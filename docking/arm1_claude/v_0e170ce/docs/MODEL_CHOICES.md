# MODEL_CHOICES

Points the parameter file (PARAMETERS.md / parameters_headline.yaml) leaves open, as implemented in `model/`.
One entry per choice: what, alternatives, why. Decided by the agent; open to the supervisor's review.

## C01 · Q-learning: state, actions, reward — SUPERSEDED by audit fix O7, O9, O22, ADD-1 (D055)
- **Superseded:** the headline learner is the SCENARIOS.md 4.1 learner (C44): dimensions face, req_quarry, req_dress, req_build, relay; Q per tonne; random tie-break; non-face dimensions start at 0; near sites keep face 0 (C80, C81). The text below is the record.
- **What:** stateless (single-state, bandit) Q-learning per community over two action dimensions: the quarry face
  (index among the site's faces, land and sea) and the relay fraction (none, 0.25, 0.5, 0.75). One decision per
  tower, at tower start; epsilon-greedy per dimension (epsilon, alpha from the file); reward = minus the community's
  own man-hours on that tower / 1000. Prior: Q_face = minus the a-priori own MH estimate of tower 0 per face;
  Q_relay = the best face prior for all fractions; ties go to the lowest index (no relay).
- **Alternatives:** states by tower index or backlog; rewards in calendar time or total MH incl. helpers;
  zero (optimistic) initial Q.
- **Why:** the file names only epsilon "per action dimension" and alpha; a bandit is the simplest learner that
  uses both. Own MH is what a community bears; it makes relays pay off only when helpers actually take leg 1.
  An engineering-estimate prior avoids absurd first choices (e.g. a 20 km face) that optimistic zeros force.

## C02 · Random draws of a strategy decision — SUPERSEDED by audit fix O7, ADD-1 (D055)
- **Superseded:** per tower u_imit, then (u_eps, u_pick) per dimension; the face's two draws are skipped for a near site or a fixed face (C81). The text below is the record.
- **What:** each tower decision takes exactly 5 draws from the decision stream, in order: imitation u, face
  epsilon u, face random index, relay epsilon u, relay random index; all always drawn.
- **Alternatives:** draw only what is needed.
- **Why:** a fixed draw count keeps the stream aligned whatever the branch, which simplifies verification.

## C03 · Imitation target — SUPERSEDED by audit fix O6, O18 (D055)
- **Superseded:** the face is copied by outcrop region (O15 region key), the other dimensions as drawn; the cost compared is own MH per tonne (C80). The text below is the record.
- **What:** with probability p_imit per tower, copy the strategy (face mode and rank, relay fraction) of the
  neighbour within R_m whose last completed tower had the lowest MH per tonne (own + help), if that is strictly
  below the community's own last value (any neighbour with a value if it has none). Copying overrides
  epsilon-greedy; a face is copied only if the site has a face of the same mode and rank.
- **Alternatives:** random cheaper neighbour; copy Q-values; compare predicted costs.
- **Why:** "copying a cheaper neighbour's strategy" read literally, with the cheapest as the target.

## C04 · Order of work inside a season — SUPERSEDED by audit fix O13 (D055)
- **Superseded:** chain quarry -> dress -> transport (or relay) -> build (SCENARIOS.md 3), build/lift course by course (C83). The text below is the record.
- **What:** towers in order; per tower the stages quarry (setup, splits, quarrying) -> transport -> dressing
  -> walling + lifting, as one sequential queue worked as a fluid schedule in days; when a tower finishes
  mid-season the next one starts the same day.
- **Alternatives:** overlapping stages; quarry all towers first; dressing at the quarry before transport.
- **Why:** simplest sequence consistent with Webster's stage list; one work party does one thing at a time.

## C05 · Who can help
- **What:** communities whose nuraghe has started (active or finished). Communities of later cohorts do not
  help (their nuraghe, and their community, is not yet in the simulation).
- **Alternatives:** every community from season 0.
- **Why:** the population ceiling counts active cohorts only; letting not-yet-started communities work would
  add an uncounted labour force.

## C06 · Requests and help jobs per season — SUPERSEDED by audit fix O3, O21 part 2 (D055)
- **Superseded:** every joinable task reached in the season is asked; helpers take several jobs while they have days left (C82). The text below is the record.
- **What:** at season start each active owner asks for help on its head task only (if that task has joinable
  work); candidates are asked in rounds (round r = the r-th candidate) until one accepts; a helper takes at most
  one job per season; a busy helper refuses without a draw and without trust loss.
- **Alternatives:** requests per task whenever it starts; several jobs per helper.
- **Why:** one job per season avoids double-booking a work party; season-start requests keep MPI exchange to
  fixed synchronisation points.

## C07 · How a helper's own nuraghe competes with helping — SUPERSEDED by addendum 2026-11-07j (C91)
- **What:** accepting a job commits the helper's whole work party (capped) for the days the job needs this
  season (computed by the owner's dry run, C26) plus walking days; its own work gets the rest of the 90 days.
  Reluctance comes from the backlog term of the acceptance logit.
- **Alternatives:** help only with spare capacity; split parties.
- **Why:** simple, and it makes the cost of helping real for active communities.

## C08 · backlog_days — SUPERSEDED by audit fix O5 (D055)
- **Superseded:** open tasks only (SCENARIOS.md 4.1), as C45. The text below is the record.
- **What:** at season start, remaining own work of the helper (current tower remaining in own hours plus the
  current tower's initial estimate x remaining towers) / (builders x hours_per_day); 0 for finished communities.
- **Alternatives:** days of help already committed; remaining work of the current task only.
- **Why:** "backlog" as days of own work outstanding; cheap to compute and shared in the ghost snapshot.

## C09 · Direction of trust
- **What:** T[a][b] = a's trust in b, held by a. Acceptance by helper h of owner o uses T[h][o]. Owner o
  updates T[o][h]: +delta_up when h helps; -delta_down when h refuses (logit refusal) after o has helped h.
  Clipped to [0, 1].
- **Alternatives:** a single symmetric trust per pair.
- **Why:** matches the file's wording (the asker's trust in the asked changes) and gives reciprocity: o helps h
  -> h trusts o more -> h accepts o's requests more often.

## C10 · Alliances and candidate ordering — SUPERSEDED by audit fix O10, O16 (D055)
- **Superseded:** no allies-first key; order by skill MULTIPLIER, -trust, distance, index (C82). The text below is the record.
- **What:** alliance = T[a][b] and T[b][a] both >= alliance_threshold. Candidate order: allies first, then
  skill in the requested stage (specialisation), then trust, distance, site index. Alliances are reported.
- **Alternatives:** allies always accept; allies share faces (shared_quarry is off).
- **Why:** the file gives alliances no other effect in P10 (tracks and shared quarry are off).

## C11 · Join hands caps — SUPERSEDED by audit fix O4 (D055)
- **Superseded:** build/lift cap = 6 x pieces of the course being laid (C83). The text below is the record.
- **What:** helper hands <= cap - own builders, cap = join_hands_per_block x pieces for quarry (4) and dressing
  (2), and 6 x n_courses (16) for walling and lifting; relay leg 1 uncapped. The owner's own hands are never capped.
- **Alternatives:** cap total hands including the owner; cap per course = 6 hands.
- **Why:** reading "build: per course, 16 courses" as 6 per course x 16 courses; capping the owner would change
  the no-cooperation baseline, which the caps are not meant to do.

## C12 · Skill credit
- **What:** owner +1 in a stage when it completes that stage of a tower (if the stage had work); helper + (its
  share of the stage task's base work) for each job. Transport carries no skill. Helpers work at their own skill
  factor (1 + n_s)^log2(b).
- **Alternatives:** +1 per job for helpers; credit only on task completion.
- **Why:** fractional credit is proportional and independent of when the task ends.

## C13 · What learning and skill discount
- **What:** quarrying main work, dressing and walling. Not setup, splits, transport or lifting.
- **Alternatives:** discount the whole stage incl. lifting.
- **Why:** the file applies learning to quarrying, dressing and building; lifting is a separate per-piece rule.

## C14 · Helper walking
- **What:** one round trip per job: MH = hands x 2 x travel_h, travel_h = walk_h, or sea_people_h if shorter;
  the walking days (2 travel_h / hours_per_day) come out of the helper's season.
- **Alternatives:** daily commuting.
- **Why:** helpers stay at the host site for the job; daily commuting over up to 10 km (2 h each way) would exceed
  the working day.

## C15 · Relay execution
- **What:** the chosen fraction's legs from site_faces; a joined helper hauls leg 1 while the owner hauls leg 2;
  whoever finishes first: the owner then joins leg 1, a helper leaves. Without a helper the owner hauls both legs.
- **Alternatives:** relays only with an accepted helper (otherwise whole-route formula).
- **Why:** keeps the strategy fixed once chosen; the leg formula differs from the whole-route one only by the
  minimum haul.

## C16 · Stone of the block draw and of each tower — SUPERSEDED by audit fix O1 (D055)
- **Superseded:** one stone per site (rank-0 land face) for mass factor and hardness on every face; no rescaling (C79). The text below is the record.
- **What:** blocks are drawn once with mf of the site's stone = class of the rank-0 land face (as site_haul.csv).
  A tower hauled from a face of another class rescales masses by mf(face)/mf(site) and uses that class's hardness.
- **Alternatives:** redraw blocks per face.
- **Why:** the draw rule scales exactly with mf (same draws, clip and target scale together), so rescaling equals
  redrawing, and the site stream keeps the stated order (residents, then blocks).

## C17 · Quarry and dressing volume per tower
- **What:** stone_m3_per_tower (565.8 m3) per tower, not the volume of the drawn blocks.
- **Alternatives:** sum of drawn masses / density.
- **Why:** matches the derived per-tower values in the file.

## C18 · Splitting party
- **What:** the owner's builders, also for relay leg 1 and for sea faces (land legs at mu_short, plus payload).
- **Why:** the file says "exceeds the work party"; the owner's party is the one that must move every piece.

## C19 · Lifted pieces
- **What:** all pieces after splitting.
- **Why:** lifting is "per piece".

## C20 · Population ceiling redraw
- **What:** if a cohort's residents exceed the ceiling, redraw all its residents (cohort sites in input order)
  from default_rng([seed, 31337, k]) for k = 1..100 and take the first draw at or below the ceiling; if none,
  scale the k = 100 draw down proportionally. Builders follow the final residents. Residents are continuous.
- **Alternatives:** k = cohort index; scale immediately.
- **Why:** the most literal reading; never triggered in the headline.

## C21 · Site order and cohorts
- **What:** the canonical site order is the row order of the site file (after subset filtering); the cohort
  permutation indexes it; empty cohorts (tiny subsets) are skipped.
- **Why:** the file order is the only order shared by every model.

## C22 · Time accounting
- **What:** seasons numbered from 0; a site's years = finish - start + 1; island calendar years = seasons until
  the last site is done.

## C23 · Fresh face — SUPERSEDED by audit fix O15 (D055)
- **Superseded:** a face is its outcrop region; a sea face on a region already opened is not fresh (C84). The text below is the record.
- **What:** a face (mode, face_id) not yet used by this community costs setup_mh once, charged to its quarry task.

## C24 · Rank invariance
- **What:** all reads of other communities within a season use the season-start snapshot (ghosts and local
  agents alike); messages are processed in sorted order; outputs are gathered and sorted on rank 0.
- **Why:** required byte-identical outputs for any number of ranks.

## C25 · Defectors
- **What:** drawn from the run stream in site order (u < defector_frac); a defector never accepts. 0 in P10.

## C26 · Days requested from a helper — SUPERSEDED by audit fix O3 (D055)
- **Superseded:** the dry run is per task from the day the owner reaches it (help_days, same arithmetic as run_tasks) (C82). The text below is the record.
- **What:** the owner's dry run of its head task with the candidate's hands and skill, over a full season,
  gives the days the helper would work; that (plus walking) is what the helper commits. If the owner itself has
  fewer days (it helps elsewhere), the helper is charged only for days worked, but keeps the reservation.
- **Why:** exact for the common case; avoids a second exchange round.

## C27 · Rails per face — SUPERSEDED by audit fix O1 (D055)
- **Superseded:** the rails flag and friction are the SITE's (rank-0 land face), applied to every land face (C79). The text below is the record.
- **What:** rails = L_m > long_min_haul_m recomputed from the parameter file; C = C01 or C038 accordingly
  (the C_site column is not trusted blindly).
- **Why:** parameter values come only from the YAML.

## C28 · Ask only with a joinable head task — SUPERSEDED by audit fix O3 (D055)
- **Superseded:** every reached joinable task is asked, not only the head (C82). The text below is the record.
- **What:** transport is joinable only when a relay is chosen (leg 1); setup and splits are owner-only work
  (a joined helper waits through them).

## C29 · Provisional faces (smoke tests only)
- **What:** if site_faces.parquet is missing, `--allow-provisional` builds one land face per site from
  site_haul.csv (mu-0.3 cost used for all mu); the run signature records faces_source = provisional_site_haul.
- **Why:** allows timing and plumbing tests before the preprocessing tables exist; not for results.

## C30 · Fluid schedule and rounding
- **What:** work progresses continuously within the season (no whole days or whole hours).
- **Why:** removes arbitrary rounding; seasons are the reporting unit.

---
# Wave 1 of the run list (D041): C31-C38

## C31 · Overrides and the run-list syntax
- **What:** a scenario's `overrides` may set any key of `parameters_headline.yaml`, nested with dots
  (`stone.density_kg_m3.basalt`); a dict value replaces the whole value at its key (SCENARIOS.md section 1).
  New keys only from SCENARIOS.md section 2 as far as wave 1 reads them: `time.start_rate`,
  `work_party.builders_rule` (`fixed`), `work_party.builders_fixed`. Scenario-level fields written by
  `scripts/runlist.py`: `sea_tables` (the row's column), `faces_parquet` (C34), `sites` (section 18 subset).
- **Driver rule:** `scripts/runlist.py` parses every row (455 rows, 640 model cells, 118 keys), resolves each
  cell and runs it only if every key is read by engine A with that value. Refused: switches and keys of
  sections 3, 4 (handover, tracks, shared quarries, fixed face, defector draw), 7, 9-16, 19 (named with their
  section); descriptive/derived entries of the parameter file (`*_formula`, `derived.*`, `time.n_phases`, ...);
  keys needing other cost rasters or stone sets. Keys read only by the sea-table builder
  (`transport.pull_kg_per_person`, `sea.coast_band_m`, ...) are accepted: their effect is in the row's
  provided sea tables.
- **Why:** an override the model does not read would run silently as the headline.

## C32 · Start rules, ceiling, work party (wave-1 keys)
- **`time.phase_frac`:** 0.1 / 0.2 / 1 = round(1/frac) cohorts by the existing cohort rule (1 = every site in the
  first season). `none` (with `start_rate_used=true`): each season acc += start_rate x N; sites start in the
  order `run_stream.permutation(N)` while started < int(acc + 1e-9) (SCENARIOS.md 3.4/5); the run ends when all
  have started and finished, or at `time.max_seasons`. `cohort` = -1 in sites.csv.
- **Not defined, so refused:** `phase_frac none` with `start_rate_used=false` (demography, section 9); a
  population ceiling under an unphased start (the ceiling is per active cohort). Every run-list row that is
  unphased sets `population_ceiling=none`.
- **`work_party.population_ceiling=none`:** no ceiling. **`builders_rule=fixed`:** builders = builders_fixed;
  the residents draw is still made.
- **`stages.webster_day_fix=false`:** every Webster man-day at `hours_per_day`. Note: with 8 h days only the
  Webster quarry figure (5 h) changes, and the headline does not use it (joints/scree rule), so R408 equals
  the headline in this model except for its signature.
- **Defectors:** unchanged (C25); any `defector_frac > 0` is refused in wave 1 because SCENARIOS.md 4.1 draws
  them differently (after the start permutation, without replacement).

## C33 · Section-22 outputs and day resolution — partly SUPERSEDED by audit fix R1, R2 (D055)
- **Superseded part:** sites_s22 mh_quarry includes the splits (no mh_split column); island.json calendar_years_to_finish_all = the section-22 island time (C86).
- **Files:** per seed `sites_s22.csv` and `island_s22.json`, next to the unchanged sites.csv, helpers.csv,
  trust.csv, island.json, face_use.csv (identity rule).
- **Columns:** seed, UID, TWR_N, builders, mh_total, mh_own, mh_received, mh_given, mh_quarry, mh_dress,
  mh_transport, mh_build, mh_lift, mh_setup, mh_split, mh_track, mh_walk, start_season, finish_season, tonnes,
  phase, start_day, finish_day, finish_t_in_season, run_signature.
  - mh_received = the helpers' hours charged to the site (work + walk), so mh_total = mh_own + mh_received;
    mh_walk = the helpers' walk (mh_helper_walk); mh_track = 0 (no tracks in wave 1); mh_split kept so the
    stage columns add to mh_total.
  - tonnes = stone of all towers as hauled (tower masses x the mass factor of the face stone used).
  - phase = cohort (empty when unphased).
- **Days:** the season is a fluid schedule (C30); a site's own work is placed at the start of its season and
  any help it gives after it. finish_t_in_season = days of own work used in the finish season when the last
  tower completed; finish_day = finish_season x season_days + ceil(t) - 1 (0-based day index, day 0 = first
  day of season 0; work ending at t lies in day ceil(t) - 1); start_day = start_season x season_days (sites
  start at a season start).
- **Island time (island_s22.json):** phased: (max finish_day + 1) / 90, with 90 fixed whatever season_days is
  (SCENARIOS.md 17/22); unphased: latest finish season counted from 1 (max finish_season + 1, = island.json's
  calendar_years_to_finish_all). Island man-hours = sum of mh_total. If any site is unfinished at
  max_seasons, island_time is null and finished = false.

## C34 · Derived tables under overrides: rebuild the face set, not re-rank — SUPERSEDED by C39-faces (D045)
- **Superseded (2026-11-04, D043/D045):** the face set is now the k cheapest faces by mu-0.3 cost, which does not
  depend on drag / walk speed or min_haul, so the per-speed rebuild below is withdrawn and the 14 per-speed
  variants are no longer built (the one built, fv_104c9b532b, was deleted). The text below is the record.
- **Fact:** prep_faces.py keeps per site the k fastest faces by trip time
  max(C,min_haul)/drag + max(L,min_haul)/walk + load_unload (C at mu 0.38 or 0.1 by the rails rule), with a
  search cut-off on the same bound. A change of drag_speed_ms, return_walk_ms or min_haul_flatm changes the
  weights of C and L (min_haul clips both), so faces outside the stored k can enter the set: re-ranking the
  stored faces is not enough. Measured for drag 0.6 m/s (R081): the land face set differs at 623 of 7,167
  sites, the order at 1,394, the rank-0 face at 35. So the set is rebuilt.
- **Rule:** the face-table parameters (drag_speed_ms, return_walk_ms, min_haul_flatm, long_min_haul_m,
  mu_short/mu_long/baseline_mu, k_quarries, kbest_max_settle, relay_fractions, stone_rule and the stone-set keys)
  of a cell are compared with the headline file. If any differs, the run uses
  `data/processed/face_variants/fv_<hash>/site_faces.parquet`, built by prep_faces.py (same code, headline
  parameters plus only the face-table values; built automatically by `runlist.py run`, or `runlist.py prep
  <run_id>`). 14 variants serve the 14 drag / walk / min-haul rows. `face_params.json` next to a table
  records its parameters, and model/run.py refuses a run whose face-table parameters differ from its table's.
- **load_unload_h is excluded:** it adds the same constant to every trip, so it changes neither the set nor
  the order (R395, R397 use the headline table; the model's trip uses the run's value).
- **mu changes** need new cost rasters (CHECK.md section 3 item 3): refused in wave 1 (no wave-1 row).
- **stones7 (R306):** a separate step, `runlist.py prep R306`: every site's stone set = the 7 permitted classes;
  prep_faces.py with that set into `data/processed/stones7/` (site_faces.parquet, site_haul_by_mu.csv = the
  cheapest mu-0.3 face re-priced at 0.38 and 0.1, the stone set, PREP_RECORD.json). R308 stays blocked until
  `data/processed/stones7/APPROVED` exists (the lead's check, D040).
- Neighbours: C36. Sea tables are provided (C35).
- **Prep memory:** 4 workers, peak PSS ~4.7 GB (the RSS sum, ~17 GB, counts the forked workers' shared
  rasters several times); ~3 min per variant.

## C35 · Per-row sea tables
- **What:** the scenario's `sea_tables` replaces config.yaml's sea_sites_csv; the people table is
  `people_sea<kn>kn.csv.gz` in the same folder. The file's speed must equal sea.sea_kn. `sea.sea_kn=none` or an
  empty `sea_tables` = no sea faces and no helper sea trips (also not the agent's own sea rows).
- **Reading rule (sea_sets/README.md):** one extra face per mode = sea site; the trip is recomputed from the leg
  columns with the run's own parameters (drag, walk, min_haul, transfer_h, crew, boat pull, payload, sea_kn) and
  hoist work = lever/course x hoist_m per piece.
- **Reduced-pull rows (R099, R249, R251, R413):** the charged boat factor is sea.crew x
  sea.boat_pull_kg_per_person / payload = 10 x 100 / 2000 = 0.5 (the rows set boat_pull=100); mode is taken
  from the file. Checked: in these four sets the file's sea_trip_h was made with the builder's factor
  crew x pull / payload (0.212, 0.302, 0.333, 0.633) and is not what the model charges; in every other set the
  recomputed trip equals sea_trip_h (< 1e-9 h). These sets also have hoist_m > 0 at 7 sites.

## C36 · Neighbour table under other parameters
- **What:** site_neighbours.parquet holds pairs within the headline R_m (10 km) with walk_h = straight line /
  return_walk_ms. A walk-speed override rescales walk_h exactly at load (x built / run speed); a smaller R_m
  filters the pairs; a larger R_m is refused (needs a rebuilt table; no wave-1 row). Helper sea journeys come
  only from the row's people table (C35).

## C37 · Memory (outputs unchanged) — partly SUPERSEDED by audit fix run-time fix (D055)
- **Superseded part:** the trimmed block array is copied and each tower's blocks are a slice of it; candidate lists are freed after the asks (C89).
- **What:** (1) repast4py imports torch (~470 MB per process) only for value layers and torch.manual_seed;
  model/__init__.py installs a stub `torch` (unless torch is already loaded or NURAGHE_REAL_TORCH=1) that
  fails loudly on any other use; (2) a site's blocks are drawn when first needed (activation), continuing its
  site stream after the residents draw, and freed when the nuraghe is done (a later access replays the
  stream); tower index of a block as int16; (3) one index-keyed copy of the neighbour lists shared by every
  seed's model; (4) each model owns its schedule runner and is freed before the next seed.
- **Not done:** float32 masses/costs (would change results); dropping face columns (only the used columns
  reach the face dicts; the parquet frame is freed after loading).
- **Result:** peak RSS per process, one seed, whole island: 1,665 MB -> ~760 MB; 3 seeds in one process 726 MB.
  All sites active at once (R387) peaks at ~1.05 GB at activation (1.38 GB at 2,481 t per tower).
  `runlist.py` picks the process count: 8 (6.1 GB) for staged starts, 6 for all-at-once rows.

## C38 · Speed (outputs unchanged)
- **What:** season snapshots cached per agent and recomputed only for agents that are or were ACTIVE,
  activated, or received a helper report (ghosts get the cached tuple); season loops over ACTIVE agents only
  (helpers' commit flags tracked); help candidates taken from a heap in the sorted-key order; plain records
  instead of pandas rows when loading faces and building agents; vectorised neighbour loading; per-tower
  block masses cached; the site stream continues from the residents draw instead of being rebuilt.
- **Result:** ~25-30 s -> ~8.2 s per seed (one process, whole island; identity test). Identity test
  (seeds 1-3, byte-identical sites/helpers/trust/island/face_use) passed after every change.

## C39-faces · Face set = the k cheapest distinct faces at mu 0.3 (D043, D045; supersedes C34 and the v2 trip-time ranking)
- **Rule (supervisor, D043):** per site the k_quarries (5) cheapest DISTINCT faces (outcrop regions = 8-connected
  components of one class) by the mu-0.3 drag cost C03, independent of drag / walk speed. face_rank 0-4 is the C03
  order; ties are broken as in D023: C03, then class alphabetical, then face id. Rank 0 is therefore the
  site_haul.csv face at all 7,167 sites (tested), and the same route as haul_check_by_mu.csv.
- **Search:** reverse Dijkstra on the mu-0.3 raster from the site; faces are discovered in C03 order (first settled
  cell of each face). Exact stop: at the first settled cell whose cost exceeds the k-th face's C03, so every face
  tied with the k-th is seen before the tie rule picks. Cap kbest_max_settle (3 M cells) is kept and reported:
  no site hits it (max 2.36 M settled headline, 0.48 M stones7).
- **Kept from v2:** the same moves re-priced at mu 0.38 / 0.1 (C038, C01), L_m, the rails flag, relay legs and
  hand-off points; trip_h is still written but only for reporting (the model does not read it).
- **No own sea rows:** sea faces come only from the reference sea tables (D037). The v2 table (5 fastest by trip
  time at the site's mu, land and own sea rows ranked together, D023 face forced in) is kept as
  data/processed/site_faces_v2_trip_ranked.parquet; sea_check.csv is unchanged.
- **Face-table keys (model/inputs.py FACE_TABLE_KEYS):** drag_speed_ms, return_walk_ms and min_haul_flatm are no
  longer face-table keys: rows overriding them run on the headline table (check_face_table ignores them, runlist.py
  builds no variant). Still face-table keys: long_min_haul_m (rails flag and leg pricing), the mu values,
  k_quarries, kbest_max_settle, relay_fractions, the stone rule and stone-set keys (none of these is overridden
  by a ready run-list row except stone_rule = stones7, R306/R308).
- **Ties:** 22 sites (headline) / 21 (stones7) have a face outside the set tied with the 5th at the same C03;
  44 / 46 sites have ties inside the set (order by class, then id). Listed in prep_faces_stats.json.
- **Why:** the parameter file (k_quarries: "the 5 cheapest distinct quarry faces") and SCENARIOS.md 3.3 / 21 define
  the routes by mu-0.3 cost; the v2 trip-time ranking was the agent's own reading (D043).


---
# Wave 2 of the run list (D044): C40-C52
Sections 3, 4 and 7 of `data/inputs/runs/SCENARIOS.md`. Numbered from C40 (C39-faces is the face-set rule, D045).
None of these changes the headline: with no wave-2 key set, the identity check is byte-identical (D044).

## C40 · Tower-base faces and route moves (SCENARIOS.md 3.3)
- **What:** the land faces of site_faces.parquet with face_rank < k_quarries, in face_rank order (= C03 order in the
  v3 table), C = C03 and L = L_m for every face (mu 0.3, no rails). Relay legs at mu 0.3 come from the route moves
  re-traced by `scripts/prep_routes.py` (prep_faces' Dijkstra, same relaxation order; hand-off at the first route cell
  whose cumulative c03 >= f x C03, as prep_faces.route_legs, so leg lengths equal the table's). Every route adds up
  to the table's C03, C01 and L_m exactly (30,886 routes, 2,134,244 moves; the reference stored 2,134,314). The model
  refuses a routes file built from another face table (sha256). Sites with fewer than k cheapest land faces are
  recorded in signature.json (`wave2.tower_base_faces`): 2 sites (NID1009600, NID1261600: the D024 on-outcrop
  overrides, 1 face each).
- **Spec relied on:** 3.3 "These are the k = 5 cheapest quarry faces of the headline, priced at mu 0.3 ... The
  dry-ground/rails rule is not used." and "Relay leg: C/drag/3600 + L/walk/3600 + load_unload_h/2".
- **Alternative:** rescale the stored legs (priced at the site's mu) by C03/C_site (approximate).

## C41 · Tower-formula work party (3.2)
- **What:** B = int(min(200, max(50, round(round(50 + 25 (TWR_N - 1)) U)))), U = uniform(0.9, 1.1) as the first draw
  of the site stream (the blocks follow on the same stream). The residents column reports B (this base has no
  residents rule); work_party.population_ceiling must be none. `stages.tech_rules=none` and
  `builders_rule=tower_formula` are accepted only together. Constants in `scenarios/wave2_constants.yaml`, merged
  into the parameters only for scenarios that use them (the headline signature is unchanged).
- **Spec relied on:** 3.2 "with U ~ uniform(0.9, 1.1) drawn as the first draw of the site stream".

## C42 · Tower-base stages and task chain (3, 3.1)
- **What:** per tower quarry 2,500 MH (500 md x 5 h), dress 10,400, build 5,600 (walling + lift, no lift rule),
  discounted by the skill (1 + n_s)^log2(b) whatever `specialisation` is, except the lift share of the build stage
  (addendum k2, OP287): build = walling 5,600 x (1 - `lift_share_of_build`) = 2,800 MH discounted + lift 5,600 x
  `lift_share_of_build` = 2,800 MH at factor 1 (addendum k: lift is never discounted), both laid course by course by
  the course mass shares (no stair/lever rule, 3.1); the lift MH is booked as `lift` (mh_lift) and earns no ADD-7b
  credit share; setup an undiscounted extra; mass factor 1, no hardness, no within-site learning; no splitting on
  land. The chain is quarry -> dress -> [track] -> transport or
  relay -> build (the headline keeps C04: transport before dress).
- **Spec relied on:** 3 "task chain quarry -> dress -> [track] -> transport or relay -> build"; 3.1 "The skill curve
  ... still applies"; 4.1 "With false, only the owner's own work counts" (helpers earn skill only with
  specialisation); OP287 addendum k2 (docs/OP287_ADDENDUM_k2_2026-11-09.md): the lift share 0.5 of the build stage
  (as 19.5 engine B) at factor 1.

## C43 · Sea faces on the tower base (3.3, 6)
- **What:** crews of the sea face's land legs at transport.pull_kg_per_person (100 kg), like the land crews of this
  base (the headline uses mu-0.38 crews, 78.9 kg); blocks split so that no piece exceeds payload_kg and no crew
  exceeds the work party (split_cost_mh per cut); leg costs as given in the row's reference sea table.
- **Spec relied on:** 3.3 "Land crews are ceil(m / transport.pull_kg_per_person) ... Blocks are split only on a sea
  face (section 6)"; 6 "split so that no piece exceeds payload_kg (2,000 kg) and no crew exceeds the work party".

## C44 · Tower-base strategy learning (4.1, 4.4) — partly SUPERSEDED by audit fix O7, O22, ADD-1 (D055)
- **Superseded part:** the same learner now drives the headline (contradiction resolved); non-face dimensions start at Q = 0; near sites keep face 0 (C80, C81).
- **What:** dimensions face, req_quarry, req_dress, req_build, relay, [track when tracks are on]. Per tower the
  decision stream gives u_imit, then two draws per dimension (u_eps, u_pick), always, also when requests are off;
  the face dimension has no draws when `fixed_quarry_face` is set (face index fixed, 0 = cheapest). Explore
  (u_eps < epsilon): index floor(u_pick n); else argmax Q with the random tie-break = the floor(u_pick m)-th of the m
  tied maxima. Priors: face = -(whole-route MH + stage MH + setup) / tonnes of tower 0; the other dimensions start at
  the best face prior (first choices by the tie-break draw). Reward -(own MH of the tower) / tonnes, alpha update of
  each dimension's chosen action (relay only on a relay-eligible face, track only on a land face). Imitation copies
  face (same outcrop region = face_id), req, relay and track of the cheapest-per-tonne neighbour within R_m whose cost
  is below one's own (C03 otherwise). req_<stage> = 0: no request for that stage; transport is asked only for relay
  leg 1.
- **Spec relied on:** 4.1 "Dimensions: quarry_face, req_quarry, req_dress, req_build, relay {0, 0.25, 0.5, 0.75},
  and track {0, 1} when tracks are on"; "else argmax Q with a random tie-break draw"; "Reward: -(own MH of the
  tower)/tonnes"; "The face is copied by matching outcrop region"; 4.4 "fixed_quarry_face=0 (always the cheapest face,
  no draws for that dimension)".
- **Contradiction recorded:** 4.1 says Q-learning is "as in the headline", but this engine's headline learner (C01,
  C02: reward / 1000, lowest-index ties, no req dimensions) differs from the 4.1 text. The 4.1 text is implemented on
  the tower base only; the headline is unchanged.

## C45 · Tower-base acceptance and candidate order (4.1) — partly SUPERSEDED by audit fix O16, O21 part 2 (D055)
- **Superseded part:** skill multiplier order; busy = no day left (C82).
- **What:** backlog_days = remaining own hours of the open tasks of the current tower / (B x hours_per_day) (no
  estimate of later towers, unlike C08). Candidates ordered by (-skill if specialisation, -trust, distance, index),
  without the headline's "allies first" (C10). Busy helpers refuse without a draw (C06 kept). accept_fixed and the
  logit as the headline.
- **Spec relied on:** 4.1 "backlog_days(j) = sum over j's open tasks of (total - done) / (B_j hours_per_day)" and the
  4-key candidate order.

## C46 · Help mode handover (4.2; also the help_mode family on the headline base) — SUPERSEDED by addendum 2026-11-07j (C91)
- **What:** the first accepting helper does the head stage task alone with its whole party (B_helper) at its own skill:
  every chunk (setup, splits, base x skill(helper)); on a relay only leg 1. One job per season (C06): the helper works
  min(days needed, 90 - walk days); a remainder goes back to the owner's queue (asked again next season, or done by
  the owner). The owner waits while the helper works (one sequential chain), then continues; relay leg 2 after leg 1.
  Walk = B_helper x one-way distance(helper, place) / return_walk_ms / 3600 (place = the face's quarry point,
  site_faces src_x/src_y or the sea table's quarry_x/y; the site for build, where the people sea table applies when
  shorter); walk days = one-way hours / hours_per_day off the helper's season. Work and walk are charged to the owner
  (mh_by_helpers / helper_walk) and booked as given by the helper. Owner skill credit = its own share of the base
  work; with tracks the helper's leg 1 is re-priced with the helper's usable tracks.
- **Spec relied on:** 4.2 bullets ("performs the whole stage task on its own daily capacity, at its own skill",
  "The helper's walk is B_helper distance(helper, place)/return_walk_ms/3600", "leg 2 by the owner after leg 1").
- **Not specified, chosen:** the one-season cap and the owner waiting.

## C47 · Defectors (4.1)
- **What:** round(defector_frac N) sites (half-even; 1,433 at 0.2) from the run stream: permutation(N) first, then
  choice(N, k, replace=False); in phased runs the permutation is drawn and unused. Replaces C25 for every run (no
  draw when defector_frac = 0, so the headline is unchanged). Defectors refuse without a draw (logit or tie).
- **Spec relied on:** 4.1 "round(defector_frac N) sites drawn with default_rng([seed, 99991]), after the start
  permutation, without replacement".

## C48 · Tracks (4.3)
- **What:** a cell is the departing cell of a route move (C40). track = 1 on a land face: the route cells no
  community has tracked yet become the owner's; cost = track_cost_mh_per_m x their length. A community can use cells
  tracked by itself or by a current ally (mutual trust >= alliance_threshold). A route or relay leg with at least one
  usable tracked cell is priced with the cheaper of the mu-0.3 crews (100 kg; track cells max(0.5 len,
  c01 x 0.1/0.3), others c03) and the mu-0.1 crews (300 kg; track cells c01, others max(0.5 len, c03 x 0.3/0.1));
  otherwise C03 with 100-kg crews. Payers = the owner + its non-defector allies among its R_m neighbours, equal
  shares; the owner's track task follows its dress task; an ally gets a track task (share + B_ally x one-way walk to
  the quarry) after its own dress task (else after its head task); an ally with no open tasks books it at once.
  Tracks are per seed; mh_track is a sites.csv column only when tracks are on (sites_s22 mh_track always).
- **Spec relied on:** 4.3 bullets.
- **Not implementable as written:** "track_cost_mh_per_m (2.0 MH/m, or the cell's value)": no per-cell track-cost
  input exists, so the parameter is used for every cell.

## C49 · Shared quarries (4.3)
- **What:** a registry of the face regions (mode, face_id) each community has opened; the setup is not charged on a
  face that the community or a current ally opened.
- **Spec relied on:** 4.3 "no set-up is charged on a face region already opened by the community itself or by any of
  its allies".

## C50 · Pre-existing networks (7)
- **What:** group tables, seed_from tables and small-world tie lists are read from data/inputs/extra/ (never
  recomputed). hub = the file's hub flag (equal to the section-7 rule for every group of G3/G5/G20/G50; the rule for
  G9); chain = greedy nearest-neighbour path from the hub (ties by index); kmeshK = each member's K nearest members by
  a scipy cKDTree query within the group (equal distances in tree order: this reproduces the kmesh4 base of all five
  small-world files exactly, an index tie-break does not for 3 co-located pairs); complete; G133 hub as README
  section 4; G133 chain from the tribe hub (hub of its canton hubs); partners N = kmeshN over the island. Ties are
  undirected and unioned. Regions: np.quantile (linear) of site y, central = [q1/3, q2/3); dense = 30 km cells on the
  CRS-origin grid (floor(x/30 km), floor(y/30 km)) with a site count above the 2/3 quantile of occupied cells.
  Stage sets: stone = quarry and dress, move = transport (relay leg 1), build. Candidates: started communities
  within `reach` hops (breadth-first, neighbours in index order), ordered (hops, straight-line distance, index), not
  by skill; broker MH = broker_people x 2 x distance / return_walk_ms per onward hop of the BFS path, charged to the
  owner's helper_walk at each ask. Acceptance rng_j.random() < p_tie, no trust update; defectors and busy helpers
  refuse. Tie loss (P_D8): non-busy refusals of i by j on tie requests are counted; at 2 the tie leaves every stage
  set for the rest of the seed. P_D7: tie candidates first, then the non-tied R_m candidates (4.1 order, logit, trust
  updates), first 3 of the joined list.
- **Spec relied on:** section 7 (keys, shapes, "Candidates are ordered by (hops, distance, index)", "Acceptance on a
  tie: rng_j.random() < p_tie (0.9, FREE)", P_D7, P_D8).
- **Not specified, chosen:** the dense-cell grid origin; which refusals count for tie loss; when brokers are charged.

## C51 · R_m beyond the neighbour table (4.5)
- **What:** R_m larger than site_neighbours.parquet's 10 km (the factorial's 20 km): pairs from coordinates (cKDTree,
  straight line, walk = distance / return_walk_ms, people sea table when shorter), held as compact CSR views (peak RSS
  1.13 -> 0.81 GB per process). Equal to the table's pairs and distances within 10 km (test).
- **Spec relied on:** 4.5 "R_m sets the neighbour radius for requests, relays, imitation and track allies."

## C52 · Shared state needs one process
- **What:** tracks, opened faces and network ties are state shared between communities (a `World` per model); runs
  that use them must be one-process (D039 seed-parallel); more MPI ranks are refused. Allies are read from the own
  live trust and the other community's season-start snapshot.
- **Also fixed (reporting):** model/aggregate.py read run_signature with type inference, so an all-digit signature
  (about 1 run in 300) failed its own signature check; it is now read as text.

---
# Wave 3 of the run list (D049): C53-C79
Sections 8-18 of `data/inputs/runs/SCENARIOS.md` on engine A (code: model/wave3.py, hooks in community.py / sim.py /
outputs.py / run.py; constants scenarios/wave3_constants.yaml). None of these changes the headline: with no wave-3 key
set the identity check is byte-identical (D049). Streams are the ones SCENARIOS.md names, draw for draw.

## C53 · Switch plumbing
- **What:** `switch.<name>` keys are free-form dicts (`p["switch"]`), created only when a scenario sets one; `switch.a.b`
  sub-keys are applied after the dict (sorted keys), so `switch.masons.regions` / `switch.lift_graded.lift_ref_kg`
  survive "a dict value replaces the whole switch". Constants not in the parameter file (59.5, 4.91, 6.91, 6.29, 8.91,
  20 kg baskets, ramp block, ...) are in scenarios/wave3_constants.yaml, merged (`w3const`, `ramp`) only when used and
  hashed into the run's inputs. Any switch makes the model one-process (shared state, C52); switches on the
  tower-formula base are refused (not defined). The switch path re-implements build_tasks / execute_season /
  run_tasks (model/wave3.py); with a neutral switch it reproduces the headline bit for bit (tests).
- **Spec relied on:** section 1 "A dict value replaces the whole switch named by the key"; section 2 table.

## C54 · Population (section 8)
- **What:** nothing new was needed: residents_by_towers / adult_share / population_ceiling=none were wave 1 (30 cells);
  a row with lo = hi still consumes its uniform draw (numpy uniform(lo, lo) draws).

## C55 · Demographic growth (9)
- **What:** season index S (0-based) is the spec's t = s - 1; target as written; start order = run stream permutation
  (default_rng([seed, 99991]), as the unphased start); `time.start_rate_used=false` + `phase_frac=none` + switch.demog.
  Island time is the unphased rule (latest finish season).
- **Spec relied on:** 9 "At season s (t = s - 1) ... Sites start in the order default_rng([seed, 99991]).permutation(N)".

## C56 · Staged complexes (10.1) — partly SUPERSEDED by audit fix O30, R4 (D055)
- **Superseded part:** a merged slice unit builds its additions with the addition crew too; builders reports the drawn party (C87).
- **What:** units (site, tower limit); a merged slice unit is the whole site with its original party (the
  addition_crew_factor applies only when a paused site's additions start); sites.csv `cohort` = cohort of the site's
  first unit, and the population ceiling is applied to those sites per cohort. A paused site (keep built) is not ACTIVE:
  it may help others (it has started, C05), keeps its Q values and skill, and resumes at the additions' cohort start
  with `B' = max(1, floor(f B + 0.5))` (re-splits follow because pieces are split per tower at tower start).
  `s = 0` reproduces the headline outputs exactly (tested).
- **Spec relied on:** 10.1 items 1-5, "replaces B when the addition unit starts".
- **Not specified, chosen:** the merged-unit party; ceiling by first-unit cohort (never binding in the headline).

## C57 · Protonuraghi first and type cost (10.2); size draw (14.13)
- **What:** stable reorder of the base permutation, whole-site units, 10 slices. type_cost/size_draw give per-site
  (volume, height) factors: the block target per tower x volume (the draw changes), quarry / dress / build x volume,
  lift x height (and through the piece count); type_cost applies wherever it is set (only with types_first in the list).
  Size draw: k = default_rng([seed, uid_int, 2501]).choice(3, p = shares / sum) for TWR_N = 1 only.

## C58 · Peer emulation (10.3)
- **What:** "built" = assigned to an earlier cohort (the order is fixed at set-up); T_i sums TWR_N of built sites at
  straight-line distance <= R (not i itself); unbuilt sites in index order; one stream default_rng([seed, 4242, 20])
  with `choice(unbuilt, size_j, replace=False, p=w/sum w)` for cohorts 2-10.

## C59 · Food cap (11.1)
- **What:** P from the provided catchment table (`food/site_food_rXXXX.csv` -> data/inputs/extra/site_food_rXXXX.csv);
  cap with the run's season_days (90); B = max(1, min(B_drawn, cap)) after the residents/ceiling step (residents are
  unchanged and reported). The helper-hands limit min(B_helper, hands cap - B, cap - B) applies to every request,
  also relay leg 1 (no hands cap there) and handover.

## C60 · Feast attraction (11.2)
- **What:** + beta4 x surplus_t of the asking owner on R_m (logit) requests; no term with accept_fixed or on network
  ties (none of these rows has either). No cap on hands.

## C61 · Extra masonry (12) — partly SUPERSEDED by audit fix O33 part 2, O4 (D055)
- **Superseded part:** units use the site's technique and stone (C79); their build cap is per block of a course of the unit's height.
- **What:** units in the order wall, village, rifascio; k = the unit's position among the site's units (0-based); a
  village with 0 huts adds no unit. Units are "further towers": the same per-tower decision (5 draws, C02), face,
  haul, help and Q update; quarry rate = the chosen face's rule (joints/scree) x hardness; no within-site learning,
  the cross-site skill factor still applies; no lintel, masons, foundations or fill on units. Blocks:
  `default_rng([seed, uid_int, 1301, k])`, target = unit tonnes x 1000 x mf(site), rescaled by the face's mf (C16).
- **Not specified, chosen:** k numbering when a part is absent; skill on units.

## C62 · Collapse and repair (13) — partly SUPERSEDED by audit fix O27, R5 (D055) and by OP282 (queue position)
- **Superseded part:** the base is the mean CHARGED MH per finished tower (walks, lintel and broker hours included); mh_repair = MH of every repair task assigned, mh_repair_done = worked (C88).
- **Superseded part (OP282, 2026-11-09; SCENARIOS.md 13 "one build-stage repair task ... There is no help, and it
  competes with its other work"; addendum j order):** the repair is no longer worked first. Each draw with n > 0
  creates ONE new build-stage repair task (`wave3.Repair`, order key 4, creation order World.next_seq at the draw;
  a later collapse is a new task, not added to an open one, because 13 gives one task per draw), held in
  `w3.repairs`. It sits in the community's pool (C91): never asked, no parts, worked by the community's own hands
  (the hands left after the items before it, factor 1). ACTIVE owners: it competes with the own head task and the
  held parts in chain-stage then creation order (it waits for an own head of an earlier stage or an earlier-created
  build task; it takes the hands while the head is a later-created build task, blocked at its gate or waiting for
  its master, or waiting for its helpers' parts). Finished and paused communities are members of the season
  schedule while they hold repair work and do it after their held parts of earlier stages (no capacity is set aside
  before the season). Runs with no help switch apply the same rule in `wave3.execute_season` (own head and
  repairs; a finished / paused community's pool is its repairs only: `repair_only`). Accounting unchanged:
  mh_repair (assigned), mh_repair_done (worked), not in mh_total; repair hours count as the site's MH in the
  progress check (its own open task). Runs with maintenance off are byte-identical. OP283: backlog_days (4.1,
  the acceptance logit) counts the remaining MH of the open repair tasks / (B x hours_per_day), ACTIVE or not.
- **What:** one vectorised `binomial(finished real towers, p)` over all sites per season, before the requests;
  mean charged MH per finished tower = mean of the towers' own + help work (helper walks excluded); the repair is worked
  first in the owner's own days of the season (no help, no discount), also by finished or paused communities; it is
  recorded only in mh_repair (not mh_total) and does not extend the run (the run ends when all towers are built).
  Post-hoc: island end = max finish_day; remaining = max(0, occupation_years - (end - finish_day + 1)/90);
  repair_expected_mh = p x repair_frac x (sum of the site's tower MH) x remaining (sites_s22 columns).
- **Not specified, chosen:** where the repair sits in the queue ("competes with its other work" -> first;
  superseded by OP282: a build-stage task in the addendum-j order, above).

## C63 · Vault dressing (14.1), mortar (14.6), mudbrick (14.9)
- **What:** per tower: x = v x 565.8 x 59.5 x hardness of the tower's face stone; none-rule sites dress = x, else
  max(dress, x). Mortar and mudbrick additions go into the walling chunk (discounted with it). Mudbrick share sb from
  the truncated cone (top h of 14 m), block target x (1 - sb).

## C64 · Mass-graded lift (14.2)
- **What:** pieces after splitting (C19) with their mass factor; rate = draw order, order = heaviest first (stable);
  applies to every site (all are lever or stair); x the height factor.

## C65 · Earth ramps (14.3) and lift override (14.4)
- **What:** "stair sites" = sites whose lift rule (after any override) is stair, so `lift_override=stair` +
  `lift_ramp` (single-site cells) ramps every site; per tower V x earth cost + stair above h (courses with bed k x 0.9 >= h).
  Override ramp: one straight ramp of H = tower height (14 m), slope 0.2, width 3.0 (`ramp.override_*`).
  Earth cost (4.2 + rho/1000 + rho/50 x 50 x 0.000444) x 2 = 13.0208 ph/m3 at 1600 kg/m3.

## C66 · Foundations (14.5)
- **What:** 113.1 x TWR_N x depth x 4.91 as written (pi 6^2 = 113.097 not used), a joinable, undiscounted chunk of the
  first tower's quarry task (cap as the quarry chunk); label `found` (counted in mh_total, C70).

## C67 · Rubble fill (14.7)
- **What:** block target x (1 - f); rubble tonnes = f x tonnes_per_tower x mf(face stone) (x volume factor), added to the
  tower's tonnes; dress: Webster part x (1 - f), the facade extra kept. Carry: an owner-only chunk after the haul
  (label `fillcarry`), L of the chosen land face, or of face 0 on a sea face.

## C68 · Field clearance (14.8)
- **What:** budget per site from straight-line counts (incl. itself); s_t taken at tower start in build order (a prior
  estimate does not consume it); local haul = crews at mu 0.38 x the min-haul whole trip (C = L = 100 m + load);
  relay legs and hoist are scaled by (1 - s_t), the local part is an owner-only chunk.

## C69 · Bichrome facing (14.11)
- **What:** only towers whose face stone is basalt (contrast = limestone/marble distance) or limestone/marble (contrast =
  basalt); other stones have no contrast pair and are unchanged. Contrast crews at f/mu_long (Lc > 1000 m) or
  f/mu_short; slope ratio from face 0 (1 when face 0 has L = 0); the contrast haul is that of all the tower's pieces x
  share, an owner-only chunk; own legs x (1 - share).
- **Spec relied on:** 14.11 "(basalt <-> limestone/marble)", "pull 300 ... pull 78.95" (= f/mu, 78.947).

## C70 · Outputs (section 22) — partly SUPERSEDED by audit fix R1, R5 (D055)
- **Superseded part:** mh_split folded into mh_quarry; mh_repair_done added (C86, C88).
- **What:** sites.csv of a switched run: labels found / fillcarry / lintel (when on) are columns included in mh_total,
  plus mh_repair (outside), mh_levy and mh_master (breakouts of mh_by_helpers), n_units, builders_final.
  sites_s22.csv: the stage columns include the breakouts (found -> mh_quarry, fillcarry and lintel -> mh_transport) so the
  stage columns + walk still add to mh_total; then mh_found / mh_fillcarry / mh_lintel / mh_levy / mh_master /
  mh_repair / repair_expected_mh / occupation_remaining_years / volume_factor / height_factor / n_extra_units /
  builders_additions as the switch requires. island_s22.json gains a `wave3` block (island sums, mason pools).

## C71 · Lintels (14.10) — partly SUPERSEDED by audit fix O25, O26, O33 part 1 (D055)
- **Superseded part:** lintel after the haul (chain O13); asked in the season it is reached; fallback after fallback_seasons failed seasons; a sea face 0 gets the sea trip (C88).
- **What:** a gate task right before the build (after the haul and dressing of C04: "after the haul", "the build
  waits"); crew = ceil(kg / f/mu of face 0's rule), MH = crew x whole-route trip of face 0. crew > B: at each season start
  (before ordinary requests) the owner asks started communities within R_m by (-trust, distance, index), up to
  max_asks, with the normal acceptance (busy / defector rules, trust down on refusal after help); accepting parties are
  added until B + hands >= crew. Then labour is split by hands; each helper's share takes share/(hands x 8) days of its
  season plus a one-way walk to face 0's quarry (hands x distance / return_walk_ms), all booked to the owner's
  mh_lintel; trust up for the helpers. If the hands do not suffice nobody works (acceptances released, no trust gain)
  and the wait counter rises; after fallback_seasons failed seasons the own party moves it at the same MH. A lintel
  reached mid-season waits until the next season start.
- **Not specified, chosen:** position in the chain, one-way walk, released acceptances.

## C72 · Ox carts (14.12) and short haul per tonne (16.2) — partly SUPERSEDED by audit fix O29, ADD-2 (D055)
- **Superseded part:** carts follow the site's rule (O1); whole trips floored at the minimum haul parameter (C85).
- **What:** carts replace the sledge haul of a land face with the rails rule at sites with TWR_N >= min_towers, tonnes =
  the tower's stone, ceil(t/5) wagons, legs without the 100 m floor. Carry: a land face's whole trip with L <= max_m
  costs tonnes x ph_per_t (relays keep the sledge).

## C73 · Levy (15.1) — SUPERSEDED by addendum 2026-11-07j (C91)
- **What:** lists from coordinates (distance, index); the levied community may be any non-defector on the list (also one
  not yet started: the spec names no other condition); levied labour does not reduce its own work; one levied
  community per task and season, chosen when the task first works in the season; hands = min(share x B_j,
  cap - B - helper hands) at factor 1 (no skill, no credit, no walk, no trust), counted against j's season budget and as
  received help of the seat (mh_levy) and given by j.
- **Not specified, chosen:** status of j, effect on j's own work, re-selection per season.

## C74 · Master masons (15.2) — partly SUPERSEDED by audit fix O28 (D055)
- **Superseded part:** skill credit at the lower part's completion; none for the vault part (C88).
- **What:** the build stage of a needing tower splits into a lower task (walling + lift x (1 - vault_share), no owner
  credit) and a vault task (credit once to the owner, none to helpers) gated by a master. When the lower part ends the
  site joins its region's FIFO queue; the nearest free master (initial masters are unplaced: distance 0, "the first job
  has no walk") is assigned and arrives after distance / return_walk_ms / 3600 / hours_per_day days; the owner idles until
  then; the master works as one extra hand at factor 1 (hours booked as received help, mh_master). On the tower's
  completion the master is released there, the region's vault count rises, and every per_new vaults add a master at that
  site while masters < slots; then the queue is served. Regional pools: p0 apportioned by needing sites (CHECK.md 4.9).
- **Not specified, chosen:** master work booking, idle owner, timing within a season (sites act in index order).

## C75 · Haul profiles (16.1) — partly SUPERSEDED by audit fix O24, O32, ADD-2 (D055)
- **Superseded part:** walked blocks: trip(C, L) at the walking speed with the minimum-haul floor; profiles apply to land faces only (C88).
- **What:** per rule (`short` = dry-ground faces, `long` = rails faces): pull_kg sets crews and splits; `moves:c03`
  prices whole routes at C03 and relay legs on the route moves at mu 0.3 (hand-off rule of C40); speed_ms replaces
  drag_speed_ms; load_ph_per_t: MH = crews x (C/speed + L/walk) + tonnes x rate (x 0.5 on a leg). Sea faces: only the
  short pull_kg (land-leg crews and splits). Wet (dry-ground faces only): move costs READ from the provided raster at
  every stored route move (band = direction at the departing cell; this reading reproduces every stored mu-0.3 move cost
  and every face's C038, tested); wet pull 30/mu; mode all: wet labour and wet-pull splits; route_share: f = length share
  of face 0's route moves whose departing cell has the key bit, or site_wetground.csv when the site has no route; splits
  dry. Walked blocks: per piece min(sledge, cw x walking trip) with the whole-trip floor of 100 m on L.
- **Spec relied on:** 16.1 bullets; extra/README section 2-3 ("read them, never derive them").

## C76 · Stage rates (16.3)
- **What:** joints_low only on joints-rule sites; build_ph_m3 replaces walling (lift unchanged); facade_dress_ph_m3 on
  the sites that have the facade extra (>= 3 towers, as the headline), dress = (10400 + facing x rate) x hard;
  webster_dress_hours on every Webster dressing (>= 2 towers).
- **Contradiction recorded:** 16.3 "fine-dressed sites (>= 2 towers on the fine rule)" and 14.7 "fine-dressed sites
  (>= 2 towers)" vs the headline's facade extra for >= 3 towers (dress_fine_min_towers 3; derived "added for sites
  with >= 3 towers"); the headline rule is followed.

## C77 · Single site (18)
- **What:** no further mechanism: `sites`, unphased start_rate 1, fixed builders (wave 1) + C65. No neighbours, so no help.

---
# OP085 audit fixes (D055): C79-C90
Engine A changes after the spec-conformance audit OP085 (docs/audit/OP085_audit.md; response
docs/audit/OP085_response_engineA.md) and the supervisor's addenda ADD-1 and ADD-2. These intentionally change the
headline; the identity rule of earlier waves is replaced by a determinism test, a 1-vs-2-process equality test and one
regression test per fix (tests/test_audit_*.py).

## C79 · The site rule on every face (O1, O29, O33 part 2)
- **What:** technique (joints if the site sits on its outcrop, else scree), stone (mass factor, hardness) and friction
  (rails if the dry-ground route of the site's own row is > long_min_haul_m) are taken once per site from its rank-0
  land face (model/inputs.apply_site_rule) and applied to every face it uses: land faces are re-priced on the site's
  raster (C = C01 or C038; stored relay legs rescaled by C_site / C_face, hand-off points and lengths kept); sea faces
  keep the sea rule's land-leg crews (PARAMETERS.md 141) and take the site's technique and stone. Blocks are drawn
  once with the site's mass factor and never rescaled. Wave-3 rules read the same face fields, so carts (14.12), wet
  profiles (dry-ground sites) and extra masonry units (12) follow the site rule too. Each face keeps its own stone as
  `face_cls` (reporting). signature.json `op085.site_rule_O1` counts the re-priced land faces (16,661 headline).
- **Spec relied on:** PARAMETERS.md 19 ("joints if the site sits on its outcrop, otherwise scree"), 22 ("the site's row
  comes from the rails table ... The owner's rule also applies to relay legs"), 60 ("mf = density mass factor of the
  site's stone"), 64.
- **Approximation:** the 17 land faces (11 sites) that are dry ground by their own length but sit at a rails site get
  their relay legs rescaled, not re-traced on the mu-0.1 raster (not used by any near site, ADD-1).

## C80 · One learner (O7, O9, O18, O22)
- **What:** the headline uses the SCENARIOS.md 4.1 learner of the tower base (C44): dimensions face, req_quarry,
  req_dress, req_build, relay [, track]; epsilon-greedy per dimension with a random tie-break draw; reward
  -(own MH of the tower)/tonnes; face prior -(whole-route MH + stage MH + setup)/tonnes of tower 0; the other
  dimensions start at Q = 0 (the spec gives a prior for the face only); imitation compares own MH per tonne and copies
  face (by region), req and relay; a stage whose req is 0 is not asked.
- **Spec relied on:** SCENARIOS.md 4.1 (heading "all as in the headline"), lines 172-176.

## C81 · Near sites keep face 0 (ADD-1)
- **What:** `addendum.near_site_fixed_face_m` (1000 m, scenarios/spec_addendum.yaml, merged into every resolved
  parameter set and so into the run signature). A site whose rank-0 land face has L_m <= 1000 m (the same quantity as
  the rails threshold: near sites are exactly the dry-ground sites) always quarries from face 0, in the headline and on
  the tower base. Its face is never explored, never chosen by Q, never changed by imitation (the other dimensions are
  imitated) and its face Q is not updated; sea faces are not chosen either. cooperation.fixed_quarry_face, when set,
  takes precedence.
- **Streams (exactly):** decision stream default_rng([seed, uid_int, 7]), per tower: u_imit, then (u_eps, u_pick) for
  each NON-face dimension in the order req_quarry, req_dress, req_build, relay [, track]. The face's two draws are
  SKIPPED (not drawn and discarded), as for fixed_quarry_face. A far site draws (u_eps, u_pick) for the face first.
  Recorded in signature.json `op085.spec_addendum.ADD-1` with the number of near sites (6,374 of 7,167).

## C82 · Requests per task, several jobs per helper (O3, O10, O16, O21 part 2)
- **What:** at the season start each active owner plans its season alone (analytic, own builders and factors) and asks
  for help on every joinable task it reaches this season (transport only for relay leg 1; req dimension 1; a task whose
  hands cap leaves no room, or whose first joinable chunk is not reached this season, is not asked). Per task up to
  max_asks candidates in turn (round r = the r-th valid candidate of each task still without a helper); the first that
  accepts joins THAT task (one HelperSlot per task). Candidate order (SCENARIOS.md 4.1): skill multiplier
  (1 + n)^log2(b) of the stage (lower first; only with specialisation), -T(i->j), distance, index; no allies-first key.
  The days asked are those the helper would work on that task from the day the owner reaches it (help_days = run_tasks
  on a copy, same arithmetic). A helper may take several jobs a season: each acceptance reserves its days and walk at
  once; it refuses without a draw only when not started (O2 kept) or when no day of its season is left; every other
  asked candidate draws. A job whose task the owner does not reach this season costs no walk.
- **Not done:** a tower started mid-season (its strategy is drawn when the previous tower ends) is asked at the next
  season start; mid-season exchanges would break the season-synchronous MPI exchange.
- **Spec relied on:** PARAMETERS.md 147, 160 ("candidates asked per task before doing it oneself"); SCENARIOS.md 4.1
  (order, "The first max_asks (3) are asked in turn. The first that accepts helps", the acceptance draw).

## C83 · Course chunks and the build cap (O4, O13)
- **What:** chain quarry -> dress -> transport (or relay) -> build. Walling and lifting are 2 x 16 chunks, course by
  course (walling x w_k; lift of the course's pieces n w_k at that course's per-piece rate: lever k x 0.37, stair the
  last metre for k >= 1); the hands cap of course k is join_hands_per_block.build x n x w_k. A switch's lift total
  (graded, ramp, override) is spread over the courses by the same shares; extra units use equal courses of their own
  height. Priors (estimates) use one walling and one lift chunk (same sums).
- **Spec relied on:** PARAMETERS.md 156 ("persons/block ... build: per course, 16 courses"); SCENARIOS.md 3 (chain).

## C84 · Faces are outcrop regions (O6, O15)
- **What:** a face's key is its outcrop region: face_id for land faces; for a reference sea face the region (in the face
  table's numbering) of its quarry cell, from scripts/prep_sea_regions.py (data/processed/add2/sea_face_regions.csv:
  prep_faces' labelling, checked on all 35,827 land faces; 61 sea quarry cells, all on an outcrop; 19 of the 46 sea
  faces at 2 kn are on a region of one of their site's land faces). Setup, shared quarries and imitation use the key.
- **Spec relied on:** PARAMETERS.md 115 ("distinct quarry faces (outcrop regions)"), 173; SCENARIOS.md 4.1 ("copied by
  matching outcrop region").

## C85 · Minimum haul 15 (ADD-2)
- **What:** `addendum.replaces: {transport.min_haul_flatm: 15}` sets the new headline default before a row's overrides
  (rows R272, R274, R399 keep 200, 210, 300). Every whole-route floor reads the parameter: the trip rule, the sea trip's
  land legs, the cart and walked-block whole trips, the fill basket carry and the contrast haul (the wave-3 constants
  basket_min_m, bichrome_min_m, carry_min_m, walk_whole_min_m are removed). config.yaml parameters.min_haul_flatm = 15;
  the D024 overrides take haul_flatm from it. The prep scripts resolve the parameter file with the addenda
  (scripts/prep_common.load_params). Rebuilt tables: data/processed/add2/ (TABLE_HASHES_ADD2.md).
- **Not rebuilt:** the provided sea tables (their land-or-sea choice was made at 100).

## C86 · Section-22 reporting (R1, R2, R4)
- **What:** sites_s22.csv mh_quarry = quarry + splits (PARAMETERS.md 97; no mh_split column); island.json
  calendar_years_to_finish_all = the section-22 island time ((max finish_day + 1)/90 phased, latest finish season
  unphased; seasons_to_finish_all keeps the season count); `builders` (sites.csv, sites_s22.csv, builders_total) is
  the drawn party, an addition crew is reported in builders_final / builders_additions.

## C87 · Staged additions (O30)
- **What:** a staged site whose keep and additions merged into one slice builds its additions (from tower 1) with
  max(1, floor(f B + 0.5)), as a paused site does when its additions' cohort starts.
- **Spec relied on:** SCENARIOS.md 10.1 ("which replaces B when the addition unit starts").

## C88 · Wave-3 rules (O24-O28, O32, O33 part 1, R5)
- **Walked blocks (16.1):** walking trip = max(C, min haul)/0.041667 + max(L, min haul)/walk + load_h (legs: no floor,
  half load), i.e. trip(C, L, part, speed, load).
- **Lintels (14.10):** placed after the haul (chain C83); asked at the season start of the season in which the owner's
  plan reaches it (not only when it is the head task); after fallback_seasons failed seasons the own party moves it; a
  sea face 0 gets crew x the whole sea trip.
- **Repair (13):** base = mean charged MH per finished tower (every MH charged to the site for that tower: own and help
  work, levy, master, lintel help and walks, helper walks, brokers); mh_repair = MH of every repair task assigned
  (recorded when assigned), mh_repair_done = the part worked by the island's end.
- **Masons (15.2):** the lower part earns the build credit at its completion (owner and helpers); the vault part none.
- **Haul profiles (16.1):** apply to land faces only (by the site's rule); a sea face keeps the sea rule (split pull
  f/mu_short).

## C89 · Memory (run-time fix)
- **What:** draw_blocks returns a copy of the trimmed blocks (the oversized batch buffer is freed); a tower's blocks are
  the slice [searchsorted(t), searchsorted(t+1)) of it (no copy); the per-task candidate lists are index lists and are
  freed after the asks. P100 (R387 headline all at once) seed 1, one process: peak RSS 961.6 MB before, 872.6 MB after;
  runlist.auto_procs gives all-at-once rows 900 MB x (0.3 + 0.7 scale) per process, i.e. 8 processes.

## C90 · Kept after the audit (rebutted or ambiguous)
- **O2, O21 part 1** (supervisor: keep): communities of cohorts not yet started are not candidates.
- **O11** (join walk = one round trip per job for the hands that come): the spec defines the walk only for handover
  (SCENARIOS.md 4.2); join has no walk rule; C14 kept.
- **O12** (lift not discounted): PARAMETERS.md 23 discounts "quarrying, dressing and building", PARAMETERS.md 21 / 79
  list walling and lifting separately ("walling (build + lift)"); ambiguous, C13 kept.
- **O17** (an ally's track share is a task in the ally's own list): SCENARIOS.md 193 "Each payer gets a track task
  after the dress task" is the current behaviour; C48 kept.
- **O20** (broker MH per ask): SCENARIOS.md 278 "Each onward hop sends broker_people = 1 person to walk there and back
  ... charged to the owner" for every request routed along the ties; C50 kept.
- **O31** (bichrome and clearance on sea faces): SCENARIOS.md 575 / 606 replace a share of "the tower's haul", whatever
  its face; C68 / C69 kept.
- **R6:** lintel helpers' walks are in mh_lintel by SCENARIOS.md 594 ("Each helper also walks to the face-0 quarry. All
  is charged to the owner (transport stage, mh_lintel)"); master-mason hours stay in mh_received (outside labour, broken
  out as mh_master; section 22 gives no other column).

# Addendum 2026-11-07j: helper time (C91)

## C91 · Helper time: one daily pool, help parts as tasks of the helper (all help modes)
- **What (spec):** a community's B x hours_per_day is one pool for its own tasks and every help part it has accepted;
  accepting reserves nothing (C07's booking is gone: no `reserved` days, `own_days` = the season). Join: the helper's
  part is f x MH plus its walk, f = h_eff / (B_owner + h_eff); handover: the whole stage plus its walk; the part is
  worked on the helper's pool whenever the stage's upstream allows, whether or not the owner works; the owner's next
  stage waits for all parts; a part stays with its helper until done (across seasons) and the task is never asked
  again; backlog_days counts the open parts (and, OP283, the open repair tasks, SCENARIOS.md 4.1 "j's open
  tasks", for any status); levy and lintel helpers follow the same rule; reaching max_seasons with
  towers under way raises. Engine B unchanged. Code: model/helptime.py (HelpPart, SeasonSim).
- **Design:** the preferred day queue, as an event-driven fluid schedule (no season booking). With any help switch on
  (cooperation.requests, switch.levy, switch.lintel) every season is one schedule of all pools; without, each
  community runs alone as before (byte-identical to 8bd3a44, checked on the fixture: headline and masons rows with
  requests off).
- **Interpretations (not fixed by the addendum):**
  - *Hands of a part.* A help part takes at most its hands from the helper's pool (join: h_eff of the chunk; handover
    and lintel: the hands asked, B_helper; levy: share x B_j capped); the helper's own task takes the rest. The pool is
    given in order (chain stage, then creation), so a part and the helper's own work run side by side when the part
    needs fewer hands than B_helper.
  - *f per chunk.* f = h_eff / (B_owner + h_eff) is applied to each joinable chunk of the owner's remaining stage at
    acceptance (h_eff differs by course: cap per block of the course; relay leg 1 uncapped). MH = the joinable work
    (C28: quarry, dress, relay leg 1, build and lift courses); setup, splits, leg 2, hoist stay the owner's. A
    discounted chunk is worked by each party at its own factor (owner: learning/skill; helper: skill).
  - *Upstream.* Dependencies are between stages: a part is open when the owner's task is the head of its chain (and
    its gate, lintel hands or the master, is open). Within a stage the owner's and the helper's courses are not
    synchronised. Handover relay: the owner's leg 2 and hoist wait for the helper's leg 1 (4.2).
  - *Order keys.* quarry 0, dress 1, track 2, transport/relay and lintel 3, build (incl. the vault) 4; then the
    creation order (World.next_seq: tasks at tower start, parts at acceptance, repairs at their draw). A repair (13)
    is a build-stage task of the community's pool (key 4, created at its draw, no help, its own hands; also for a
    finished or paused community, after its held parts of earlier stages); OP282 removed "repairs first" (C62).
  - *Walk.* One walk per part (join: hands x 2 x travel; handover: B_helper x one way; lintel: one way), worked as
    the part's first chunk and booked to the owner as helper_walk (lintel: mh_lintel).
  - *Not asked again.* A task with an accepted request part is never asked again, even when the part is done before
    the owner's share (one request helper per task; ADD-7b's several-helper branch no longer arises).
  - *Credit (ADD-7b).* Join: f = helper base / (helper base + owner base left on the same chunks) at the split
    (= h_eff / (B + h_eff) for one cap); > 0.5 -> helper. Handover: helper. Levy, lintel: none.
  - *Levy.* One levied community per task, chosen when the task is first workable (retried in a later season if no
    community on the list has levy days left); its part takes lh / (B + lh) of the owner's remaining joinable work
    (after any request part), at factor 1, and is open only while j has levy days left (ADD-4 S2), so it can wait
    for the next season's days. C73's "levied labour does not reduce its own work" is replaced by the pool.
  - *Lintel.* Each accepting helper's hands share of the move and its walk are a part; the owner's share stays
    mh x B / hands; counts, trust and helped are booked at acceptance (as before), MH and edges when worked.
  - *Progress rule.* "Every started, unfinished site must have positive man-hours performed on its open tasks" is
    read with "its open tasks (own and help)": a site's own tasks (by anyone) and the parts it holds. The order rule
    lets an owner whose share is done wait a whole season for a part queued behind its helper's earlier work (e.g. the
    helper's next-tower quarry, stage 0, before the owner's build part, stage 4). Such a site-season is counted
    (diag_add7b.json `addj_waiting_site_seasons`), not raised; a season in which no started site's open tasks get any
    MH (a deadlock) raises. Gate waits the spec defines (lintel without hands, vault without a master) are not counted.
    **Operator clarification 9 Nov** (OP259, operator as author of addendum j; intent: deadlock prevention): this
    reading is accepted. It is an error only when no started site performs any work in a season (a true deadlock);
    single-site waits behind a helper's queue are allowed and counted in diag_add7b.json.
  - *Ranks.* Help runs need one process (parts are performed on another community's pool inside one schedule).
  - Acceptance reads the helper's live backlog (audit J1, OP272).
- **Spec relied on:** OP256_DECISIONS_2026-11-09.md, ADDENDUM j; SCENARIOS.md 4.2, 14.10, 15.1.
- **Supersedes:** C07, C46 (one-season cap, owner waiting), C73 (levy does not reduce own work; re-selection per
  season), C82 (days requested, reservation), C14 (walk once per season job -> once per part).
