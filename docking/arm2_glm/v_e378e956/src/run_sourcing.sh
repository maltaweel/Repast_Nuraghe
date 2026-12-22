#!/usr/bin/env bash
# Per-class subprocess driver: keeps every Dijkstra in its own 8 GB-cgroup process.
set -e
cd "$(dirname "$0")/.."
PY=.venv/bin/python
$PY src/sourcing.py site-nodes
for cls in "acid volcanic" "andesite" "basalt" "granite" "limestone/marble" "metamorphic" "other intrusive" "schist" "trachyte" "tuff"; do
  echo "=== dist $cls"
  $PY src/sourcing.py dist --class "$cls"
done
$PY src/sourcing.py winners
for cls in $($PY -c "
import pandas as pd
w = pd.read_csv('data/used/cache/winners.csv')
print(' '.join(sorted(set(w['cls'].dropna()) - {''})))"); do
  echo "=== pred $cls"
  $PY src/sourcing.py haul --class "$cls"
done
$PY src/sourcing.py assemble
echo "ALL DONE"
