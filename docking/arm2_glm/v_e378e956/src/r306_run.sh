#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."
PY=.venv/bin/python
export NURAGHE_CACHE_DIR=data/used/cache_stones7
export NURAGHE_SETS_FILE=data/used/cache_stones7/site_stone_sets_stones7.csv
$PY src/sourcing.py site-nodes
for cls in "acid volcanic" "andesite" "basalt" "granite" "limestone/marble" "metamorphic" "trachyte"; do
  echo "=== dist $cls"
  $PY src/sourcing.py dist --class "$cls"
done
$PY src/sourcing.py winners
for cls in $($PY -c "
import pandas as pd
w = pd.read_csv('data/used/cache_stones7/winners.csv')
print(' '.join(sorted(set(w['cls'].dropna()) - {''})))"); do
  echo "=== haul $cls"
  $PY src/sourcing.py haul --class "$cls"
done
NURAGHE_ASSEMBLE_OUT=data/used/haul_tables_stones7.csv $PY src/sourcing.py assemble
echo "R306 DONE"
