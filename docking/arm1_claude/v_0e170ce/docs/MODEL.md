# MODEL: agent-based model of nuraghe construction (ODD-style description)

Code: `model/` (Python, repast4py 1.3.1, mpi4py). Framework: Repast4Py (Collier & Ozik 2022), the
distributed Python member of the Repast suite, which partitions agents over MPI ranks and keeps
"ghost" copies of agents near rank borders. Structure follows the three elements of an ABM in
Macal & North (2014): **agents** (communities), their **relationships** (neighbourhood, help,
trust, alliances, imitation) and the **environment** (sites, quarry faces, routes, seasons).
Parameter values and formulas: `data/inputs/params/parameters_headline.yaml` and `PARAMETERS.md`
only (nothing hard-coded; `tests/test_model_params.py` guards against literals). Open points the
specification leaves to the modeller are listed in `docs/MODEL_CHOICES.md` (C01–C30).
Run-list extensions: wave 1 (C31–C38, D041); faces (C39-faces, D045); wave 2 (C40–C52, D044): the tower-formula
base of SCENARIOS.md section 3 (`model/towerbase.py`, route moves from `scripts/prep_routes.py`), the cooperation
switches and rule sets of section 4 (handover, tracks, shared quarries, defectors, the 4.1 learner) and the
pre-existing networks of section 7 (`model/networks.py`).

## 1. Purpose

Estimate the labour (man-hours, MH) and calendar time (seasons = years) needed to build the
7,167 nuraghi of Sardinia, stage by stage (quarrying, dressing, transport, walling, lifting), when
communities with small work parties build their own towers and may ask neighbours for help.
The headline scenario is **P10**: construction phased in 10 cohorts of 10% of the sites.

## 2. Entities, state variables and scales

**Agents: `Community`** (`model/community.py`), one per site (UID). State:

| Symbol / field | Meaning | Source |
|---|---|---|
| `T` = `TWR_N` | towers of the site | site file |
| `type` | `TYPE` (selects stair or lever lifting) | site file |
| `res`, `B` | residents ~ U[lo,hi] by T; builders `B = max(1, floor(adult_share*res + 0.5))` | work_party |
| `m_j`, `tower(j)` | block masses and their tower (drawn once) | stone.block_draw_rule |
| `faces` | candidate quarry faces (land, sea) with costs C, L, legs | site_faces.parquet |
| `status` | waiting / active / done | phasing |
| `t` | current tower (0-based) | |
| `tasks` | remaining work of the current tower (stage tasks, chunks) | |
| `n_s` | skill: towers done in stage s (quarry, dress, build), incl. help given | cooperation.b |
| `T[a][b]` | a's trust in b (default trust0) | cooperation |
| `Q_face`, `Q_relay` | Q-values of the strategy dimensions | C01 |
| `helped` | communities this one has helped (for delta_down) | |

**Environment**: the site points (EPSG:25832) in a repast4py `SharedCSpace`; per-site quarry faces
and haul routes (preprocessing tables, INTERFACE part A); the neighbour graph (pairs within
`R_m` = 10 km, with walking or boat time for people).
**Scales**: time step = one season = 90 working days = one year; work within a season is a
continuous (fluid) schedule in days; space = the island (30 m routing grid in preprocessing).

## 3. Process overview and scheduling (one season)

The repast4py `SharedScheduleRunner` calls `Model.step` once per tick (= season):

1. **Phasing.** If every site of the current cohort is done, the next cohort starts now (season-start
   rule); cohorts come from `default_rng([seed, 4242]).permutation(N)`, cohort k =
   `order[floor(kN/10):floor((k+1)N/10)]`. Newly started communities set their Q prior and plan tower 0.
2. **Ghost synchronisation** (`context.synchronize`): every community's season-start snapshot (status,
   builders, skills, backlog_days, last cost per tonne, last strategy, trusted set) is copied to the ranks
   that border it (buffer = `R_m`). All reads of other communities in this season use this snapshot.
3. **Requests.** Each active community whose head task is joinable picks up to `max_asks` candidates within
   `R_m` (started communities only), ordered allies first, then skill in the stage, trust, distance (C10).
   In round r = 1..max_asks every unserved owner asks its r-th candidate (MPI all-to-all); each helper
   handles incoming requests in owner order: busy (already committed) -> refuse; otherwise accept with
   p = logistic(beta0 + beta1 T[h][o] - beta2 backlog_days_h - beta3 dist_km), drawn from the helper's
   decision stream. Owners update T[o][h] (+delta_up on help; -delta_down on refusal when o had helped h).
4. **Execution.** Addendum 2026-11-07j (C91): accepting reserves no days. An accepted request is a help part,
   a task of the helper: join = f x MH of the stage (+ walk), f = h_eff / (B_owner + h_eff); handover = the
   whole stage (+ walk); levy and lintel helpers alike. Each community's B x 8 h a day is one pool given to
   its open tasks (own head task and help parts whose stage is open) in chain-stage order, then creation
   order; the next stage waits for all parts; a part stays with its helper until done. With any help switch
   on, the season is one event-driven fluid schedule of all pools (model/helptime.py, one process); without,
   each community runs its tasks alone as before. When a tower completes: Q update, skill credit, next tower
   planned (strategy decision) at once.
5. **Reports.** Helper hours, walking hours and skill credit go back to the helpers' ranks (all-to-all).

The run stops when the last cohort is complete. Reaching `max_seasons` with towers under way raises an error
(addendum j).

## 4. Design concepts

- **Adaptation / learning**: epsilon-greedy Q-learning over (quarry face, relay fraction), per tower (C01);
  within-site learning (1-rate)^t vs skill (1+n_s)^log2(b), the owner takes the larger discount (never both).
- **Social learning**: imitation with p_imit per tower of the cheapest neighbour's strategy (C03).
- **Interaction**: help requests in join mode, relay leg 1, trust, alliances (mutual trust >= 0.7).
- **Stochasticity**: only through the named streams: site `default_rng([seed, uid_int])` (residents, then
  blocks), decision `default_rng([seed, uid_int, 7])` (strategy draws, acceptance draws), run
  `default_rng([seed, 99991])` (defectors), phase `default_rng([seed, 4242])`, ceiling
  `default_rng([seed, 31337, k])`. Stream definitions are parsed from the parameter file strings.
- **Observation**: see section 8.

## 5. Initialisation

Sites (input order of the site file, optionally a subset) -> cohort index; residents (first draw of each
site stream), the population ceiling per cohort (redraw/scale rule, C20), builders; blocks (rest of the site
stream: lognormal(log(450 mf), 0.6) clipped to [60 mf, 2400 mf] until 1350 t x T x mf, crossing block included,
assigned to towers in draw order; mf = density/2386 of the site's stone, C16); defectors (run stream; 0 in P10).
Each rank creates only the communities whose point lies in its part of the `SharedCSpace`.

## 6. Input data

`config.yaml` paths: site file (`data/nurnet_nuraghi_7167_v2.gpkg`: UID, TYPE, TWR_N, TWR_FILL),
`site_stone_sets.csv` (hashed, provenance), `data/processed/site_faces.parquet`,
`data/processed/site_neighbours.parquet` (INTERFACE part A). Residents come only from the work-party
rule (no external population input). Without `site_faces.parquet` the model refuses to run unless
`--allow-provisional` (smoke tests only; then one face per site from `site_haul.csv`, mu-0.3 cost for all mu).

## 7. Submodels (notation; all values from the YAML)

Let V = tonnes_per_tower*1000/2386 m3 (565.8), h(s) = hardness of stone s, mf(s) = density(s)/2386.
Per tower t, face f, relay fraction index r (0 = none):

- **Quarry** (stage `quarry`): `setup_mh` if f is fresh for this community (C23); `split_cost_mh` per cut;
  main work = rate x V x h, rate = 11.1 (joints) if the site is on the face's outcrop else 2.0 (scree);
  x owner factor.
- **Splitting**: pieces k_j = fewest equal pieces with ceil(m_j/k/pull) <= B (and m_j/k <= payload on sea
  faces); pull = f_person_kgf/mu, mu = 0.1 if the route L > 1,000 m else 0.38 (sea land legs at 0.38).
- **Transport**: crew = ceil(piece/pull); land MH = sum crew x [max(C,100)/0.27/3600 + max(L,100)/1.39/3600
  + 0.25]; C = C01 (rails) or C038 at the site's mu. Relay (C03 > 300, r>0): leg i MH = sum crew x
  [C_i/0.27/3600 + L_i/1.39/3600 + 0.125]. Sea: per-crew `sea_trip_formula` with boat_factor = 0.5 and land
  crews at 78.95 kg/person, plus hoist 0.411 ph per piece per metre of cliff (hoist_m).
- **Dressing**: 0 if T <= 1; 1,300 md x 8 h per tower if T = 2; plus the facade extra
  pi (R+r) s x 0.5 m x (131.2 - 40.95) ph/m3 = 18,975 ph per tower if T >= 3; x h(s) x owner factor.
- **Walling**: 700 md x 8 h x (1 - 0.5) = 2,800 ph per tower x owner factor.
- **Lifting**: pieces x (stair: (1-w0) x 0.37 x 1.0/0.9 = 0.370 ph; lever for 'Nuraghe a corridoio
  (protonuraghe)': sum_k w_k k 0.37 = 2.179 ph), w_k = truncated-cone course mass shares (16 courses).
- **Owner factor** per stage: min((1-0.15)^t, (1+n_s)^log2 0.85). Helpers use (1+n_s,h)^log2 0.85.
- **Seasons**: capacity = 90 days x B x 8 h; a chunk with own hands B (factor f_o) and helper hands H
  (factor f_h) progresses at 8 (B/f_o + H/f_h) base-hours per day (fluid schedule; C04).
- **Join caps**: helper hands <= cap - B; cap = 4 x pieces (quarry), 2 x pieces (dress), 6 x 16 courses
  (walling and lifting); relay leg 1 uncapped (each block's own crew).
- **Helper walking**: hands x 2 x travel_h (travel_h = walk_h or sea_people_h if shorter), once per help part
  (addendum j: the first chunk of the part).

## 8. Outputs (per seed, `results/<version>/<scenario>/seed_NNN/`)

`sites.csv` (per site: MH by stage quarry, dress, transport, build, lift, setup, split, helper_walk; total;
own; by helpers; given to others by stage; start/finish season; years; residents; builders; cohort;
counts of help, relay towers, imitations, explorations, faces used; skills), `helpers.csv` (edge list helper
UID -> owner UID, stage, MH work, MH walk), `trust.csv` (pairs, trust both ways, alliance flag),
`island.json` (total MH, MH by stage, seasons/calendar years to finish all, mean years per nuraghe,
residents and builders total and per cohort with start/finish seasons, max active-cohort residents,
% of nuraghi in the simulation and finished, help events, alliances). Every file carries the
**run signature** = first 12 hex of sha256(resolved params + scenario + input SHA256s), also in
`signature.json`. `model/aggregate.py` writes per-site mean/min/max over seeds to
`aggregate_sites.csv` and `aggregate_sites.gpkg`.

## 9. Parallelism and reproducibility

Sites are partitioned spatially by the repast4py `SharedCSpace` (grid of rank sub-domains) with a ghost
buffer of `R_m`, so each rank sees every neighbour of its communities. Cooperation messages (requests,
responses, confirmations, helper reports) are explicit `alltoall` exchanges, processed in sorted
(helper, owner) order; all neighbour reads use the season-start snapshot; every random draw belongs to
one community's own stream; results are gathered and sorted by site on rank 0. Hence the outputs are
byte-identical for any number of ranks (tests: 1 vs 3 and 1 vs 4 ranks, help switches off) and for repeated
runs. Addendum j: help parts are worked on the helper's pool in one schedule of all communities, so runs with
a help switch on need one process (as tracks, networks and the wave-3 switches, D039).

## 10. How to run

```
mpirun --allow-run-as-root -n 4 .venv/bin/python -m model.run --config config.yaml \
   --params data/inputs/params/parameters_headline.yaml --scenario headline_P10 --seeds 1 100 \
   [--subset uids.txt] --out results/<version>/headline_P10/
.venv/bin/python -m model.aggregate --config config.yaml --run results/<version>/headline_P10/
.venv/bin/python -m pytest tests/test_model_*.py
```

## References

- Collier, N. and Ozik, J. (2022). Distributed Agent-Based Simulation with Repast4Py. *Proceedings of the
  2022 Winter Simulation Conference*, IEEE. doi:10.1109/WSC57314.2022.10015389.
- Macal, C. M. and North, M. J. (2014). Introductory tutorial: agent-based modeling and simulation.
  *Proceedings of the 2014 Winter Simulation Conference*, IEEE.
- Grimm, V. et al. (2020). The ODD protocol for describing agent-based and other simulation models: a second
  update. *JASSS* 23(2): 7. (structure of this document)
