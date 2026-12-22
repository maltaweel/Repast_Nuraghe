# Interface between preprocessing (haul tables) and the ABM

Project root = this arm's folder (the folder that holds `config.yaml`). All paths in code come from `config.yaml` (relative to the root). Parameter values come ONLY from `data/inputs/params/parameters_headline.yaml` (read it, never hard-code its numbers). Inputs are read-only: `data/nurnet_nuraghi_7167_v2.gpkg`, `data/inputs/**`. Decisions so far: `DECISION_LOG.md` (D001–D026). Python: `.venv/bin/python` (repast4py 1.3.1, mpi4py, numpy, scipy, pandas, geopandas, rasterio, networkx, SALib, pytest). MPI: `mpirun --allow-run-as-root -n N`.

## A. Preprocessing outputs (written by `scripts/prep_*.py`, consumed by the model)

All in `data/processed/`, deterministic, with `PREP_NOTES.md` documenting method and checks.

1. `cost_mu038_25832_u16.tif`, `cost_mu01_25832_u16.tif`: 8-band uint16 drag-cost rasters by the file's `drag_cost_formula`, diagonal d = 30*sqrt(2) (D026). Band order N, NE, E, SE, S, SW, W, NW; band k = cost of moving FROM the cell INTO its neighbour k; 0 = no move (either cell nodata). A script check must show the same formula at mu 0.3 reproduces the supplied raster exactly island-wide.

2. `site_faces.parquet`: one row per (site, face). Columns:
   - `UID`, `face_rank` (0 = cheapest), `mode` (`land` | `sea`), `face_id` (int: a connected outcrop region of an allowed class; regions = 8-connected components of that class's outcrop cells), `source_class`, `on_outcrop` (bool; site cell inside an allowed outcrop of this face; only possible for rank-0 land), `snapped`, `override` (D024 islands).
   - land: `C03`, `C038`, `C01` (flat-m along the route found at mu 0.3, re-priced with each mu's raster on the SAME moves), `L_m` (real metres), `rails` (bool: L_m > long_min_haul_m), `C_site` (= C01 if rails else C038), relay legs for `relay_fractions` f in {0.25, 0.5, 0.75}: hand-off cell = first route cell where cumulative mu-0.3 cost >= f × C03; columns `leg1_C_f25`, `leg1_L_f25`, `leg2_C_f25`, `leg2_L_f25` (at the site's mu) etc., plus `handoff_x_f25`, `handoff_y_f25`.
   - sea: `C1`, `L1` (quarry face → landing A, land leg, priced at mu 0.38 per `sea_face_crews`), `sea_km` (boat leg, 90 m blocks, coastal band), `C2`, `L2` (landing B → site), `hoist_m` (0 for beach landings; cliff height for hoist landings ≤ hoist_max_z_m), landing ids. Only for sites AND faces within coast_band_m of the coast.
   - k = `k_quarries` (5) cheapest distinct faces per site by trip time per crew at the site's mu (land) and by `sea_trip_formula` (sea). Keep both: up to 5 land + sea faces that beat the 5th land face. The min haul rule (`min_haul_flatm`) applies per the trip formula, not to stored C/L.
   - Must agree with `site_haul.csv` (D023/D024) on the rank-0 land face class/cost for the 0.3 surface (test this).

3. `site_neighbours.parquet`: pairs (UID_a, UID_b) with straight-line distance ≤ `R_m` (10 km): `dist_km`, `walk_h` (straight-line dist / return_walk_ms; state if a route-based walk is used instead), `sea_people_h` (if both within `people_walk_to_landing_m` of landings and sea journey ≤ `people_max_h`, else null).

## B. ABM (`model/` package, repast4py, MPI)

- Entry: `model/run.py --config config.yaml --params data/inputs/params/parameters_headline.yaml --scenario <name> --seeds 1 100 [--subset <file of UIDs>] --out results/<version>/<scenario>/`.
- Scenario = the headline params plus named overrides from `scenarios/*.yaml` (for now only `headline_P10`).
- Random streams exactly as the params file states (`site_stream`, `decision_stream`, `run_stream`, phase stream 4242, ceiling stream 31337).
- Outputs per seed: per-site man-hours by stage (quarry, dress, transport, build, lift, setup, split, helper walk), per-site start/finish season, helpers by stage (edge list: helper UID → owner UID, stage, MH), trust/alliance edges at the end, island totals: total MH, calendar years (seasons) to finish all, mean years per nuraghe, total working population (residents and builders; per cohort when phased), % of nuraghi in simulation. Aggregates across seeds: per-site mean/min/max MH → CSV + GPKG/shapefile.
- Run signature: hash of resolved params + scenario + input SHA256s, written with every output.
