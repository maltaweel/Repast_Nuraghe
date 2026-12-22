#!/usr/bin/env bash
# Copernicus GLO-30 DEM tiles covering Sardinia (8.1-9.9E, 38.8-41.3N), 30 m.
set -e
cd "$(dirname "$0")/../data/raw/glo30"
for tile in N38_00_E008_00 N38_00_E009_00 N39_00_E008_00 N39_00_E009_00 N40_00_E008_00 N40_00_E009_00 N41_00_E008_00 N41_00_E009_00; do
  f="Copernicus_DSM_COG_10_${tile}_DEM/Copernicus_DSM_COG_10_${tile}_DEM.tif"
  out="Copernicus_DSM_COG_10_${tile}_DEM.tif"
  if [ ! -s "$out" ]; then
    echo "fetching $tile"
    curl -sf -o "$out" "https://copernicus-dem-30m.s3.amazonaws.com/${f}" || echo "FAILED $tile"
  fi
done
echo "done"
