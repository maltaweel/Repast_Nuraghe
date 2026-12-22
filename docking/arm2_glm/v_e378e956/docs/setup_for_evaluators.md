# Setup for outside evaluators (nuraghe-construction ABM, GLM arm)

Status: DRAFT — completed alongside the headline deliverables.

## Software

- Linux container, Python 3.13 (`uv venv .venv && uv pip install -r requirements.txt`):
  numpy, pandas, geopandas, shapely, pyproj, rasterio, rioxarray, scipy, sqlalchemy,
  psycopg2-binary, networkx, matplotlib, SALib, pytest, pyyaml, pyarrow; repast4py 1.3.1
  with mpi4py over OpenMPI (build needs MPI headers: `apt install libopenmpi-dev openmpi-bin`).
- MPI smoke: `mpirun --allow-run-as-root -np 2 .venv/bin/python src/model/mpi_runner.py 30`
  (single run of the 30 smallest sites, ~1 min).

## Data

All model inputs are the shared cross-model files (identical on both arms), read from
`../data/inputs/` relative to the project root; SHA256 of every file is recorded in the
input check-in and in `data/inputs/**/SHA256SUMS.txt`:

| Input | File |
|---|---|
| Parameters (canonical) | `params/parameters_headline.yaml` (+ PARAMETERS.md) |
| Sites (7,167, EPSG:25832) | `nurnet_nuraghi_7167_v2.gpkg` |
| Stone rule + per-site sets | `stone/STONE_RULE.md`, `stone/site_stone_sets.csv` |
| Drag cost mu 0.3 (8 bands) | `costsurface/sardinia_drag_cost_8dir_mu03_25832_int.tif` |
| Drag cost mu 0.38 / mu 0.1 | `costsurface_mu/*.tif` (reference, uint16 where needed) |
| Slope, DEM (Copernicus GLO-30) | `costsurface/sardinia_slope_deg_25832.tif`, `dem/sardinia_dem_GLO30_25832.tif` |
| Lithology | `geology/sardinia_lithology_25832.shp` |
| Sea (canonical) | `sea/sites_haul_sea2kn.csv`, `sea/people_sea2kn.csv.gz` |

Nurnet's data (GeoPortal) is accessed read-only for preprocessing extracts; the site set,
stone sets, cost surfaces, sea tables and parameters above are the canonical copies.
Users can download Nurnet's data from https://geo.nurnet.net; nothing is bundled.

## Run

- Tests first: `.venv/bin/python -m pytest tests/ -q` (inputs, model mechanics; identity
  test scalar vs MPI included).
- Headline batch: `mpirun -np K .venv/bin/python src/model/mpi_runner.py` (all 7,167
  sites, seeds 1..100, P10 cohorts; K up to 20). Outputs: `results/headline/`
  (summary.json with run signature, done_season.npy, per_site_mh_seed*.csv).
- Aggregate deliverables: `.venv/bin/python src/aggregate.py`.
- Expected runtimes: ~30 s/seed single-core for the island (~1 h for 100 seeds);
  minutes on 20 MPI ranks. Preprocessing (sourcing/haul tables) is shared and already
  verified against the reference.

## Verification

- Fixed seeds 1..100 shared across scenarios and arms; per-site RNG streams per
  parameters_headline.yaml (site: default_rng([seed, uid_int]); decisions:
  default_rng([seed, uid_int, 7]); cohorts: default_rng([seed, 4242])).
- Identity test: scalar vs MPI engines on a 30-site seed-1 subset must match exactly
  (tests + results/headline signature).
- Decision log: DECISION_LOG.md (D-001.., one entry per choice with source or ASSUMPTION).
