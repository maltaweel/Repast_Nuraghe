#!/bin/bash
# D063: full list on the fixed code (3.13.5, add4 flags OFF), rows in list order, automatic procs (8 GB cap, max 8);
# stops at the first failure (the lead: no fixes mid-run). Log: logs/clean_full.log
cd "$(dirname "$0")/.."
LOG=logs/clean_full.log
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMBA_NUM_THREADS=1
while pgrep -f "release_r3/scripts/run_seeds_parallel" >/dev/null; do sleep 10; done
echo "$(date -u +%FT%TZ) debug batch idle; full list starts ($(wc -l < results/clean/FULL_LIST_ROWS.txt) rows)" >> $LOG
for r in $(cat results/clean/FULL_LIST_ROWS.txt); do
  echo "$(date -u +%FT%TZ) START $r" >> $LOG
  .venv313/bin/python scripts/runlist.py run $r > /tmp/full_$r.log 2>&1
  rc=$?; grep -E "^DONE|FAILED|already done" /tmp/full_$r.log >> $LOG
  if [ $rc -ne 0 ] || grep -q "FAILED\|Traceback" /tmp/full_$r.log; then
    echo "$(date -u +%FT%TZ) FAILED $r rc=$rc (log /tmp/full_$r.log; results/clean/$r/runlist.log)" >> $LOG; exit 1
  fi
  echo "$(date -u +%FT%TZ) END $r" >> $LOG
  rm -f /tmp/full_$r.log
done
echo "$(date -u +%FT%TZ) FULL LIST COMPLETE" >> $LOG
