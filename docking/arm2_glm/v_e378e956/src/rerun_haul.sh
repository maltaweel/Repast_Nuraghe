#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."
PY=.venv/bin/python
for cls in $($PY -c "
import pandas as pd
w = pd.read_csv('data/used/cache/winners.csv')
print(' '.join(sorted(set(w['cls'].dropna()) - {''})))"); do
  echo "=== haul $cls"
  $PY src/sourcing.py haul --class "$cls"
done
echo "HAUL REDONE"
