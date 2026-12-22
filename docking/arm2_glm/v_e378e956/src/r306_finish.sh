#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."
export NURAGHE_CACHE_DIR=$PWD/data/used/cache_stones7
export NURAGHE_SETS_FILE=$PWD/data/used/cache_stones7/site_stone_sets_stones7.csv
export NURAGHE_ASSEMBLE_OUT=$PWD/data/used/haul_tables_stones7.csv
PY=.venv/bin/python
rm -f "$NURAGHE_CACHE_DIR"/winners.csv "$NURAGHE_CACHE_DIR"/quarry_*.csv
$PY src/sourcing.py winners
for cls in $($PY -c "
import pandas as pd
w = pd.read_csv('$NURAGHE_CACHE_DIR/winners.csv')
print(' '.join(sorted(set(w['cls'].dropna()) - {''})))"); do
  echo "=== haul $cls"
  $PY src/sourcing.py haul --class "$cls"
done
$PY src/sourcing.py assemble
echo "R306 DONE"
