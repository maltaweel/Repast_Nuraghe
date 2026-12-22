#!/bin/bash
# D065: full list with ADD-4 L2+L3 ON (defaults), 3.13.5, results/clean_L2L3, list order from the top, auto procs (<=8, 8 GB);
# starts only after the L2+L3 checkpoint completed without error; stops at the first failure. Log: logs/clean_full_L2L3.log
cd "$(dirname "$0")/.."
LOG=logs/clean_full_L2L3.log
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMBA_NUM_THREADS=1
until grep -qE "L2L3 COMPLETE|FAILED" logs/clean_L2L3.log 2>/dev/null; do sleep 20; done
if grep -q "FAILED" logs/clean_L2L3.log; then echo "$(date -u +%FT%TZ) NOT STARTED: the L2+L3 checkpoint had a failure" >> $LOG; exit 1; fi
mkdir -p results/clean_L2L3/checkpoint
for r in R002 R008 R016 R019 R038 R007 R009 R053 HAUL10; do mv results/clean_L2L3/$r results/clean_L2L3/$r.log results/clean_L2L3/checkpoint/ 2>/dev/null; done
echo "$(date -u +%FT%TZ) full list (L2+L3) starts: $(wc -l < results/FULL_LIST_ROWS_L2L3.txt) rows" >> $LOG
for r in $(cat results/FULL_LIST_ROWS_L2L3.txt); do
  echo "$(date -u +%FT%TZ) START $r" >> $LOG
  .venv313/bin/python scripts/runlist.py run $r > /tmp/fullL_$r.log 2>&1
  rc=$?; grep -E "^DONE|FAILED|already done" /tmp/fullL_$r.log >> $LOG
  if [ $rc -ne 0 ] || grep -q "FAILED\|Traceback" /tmp/fullL_$r.log; then
    echo "$(date -u +%FT%TZ) FAILED $r rc=$rc (log /tmp/fullL_$r.log; results/clean_L2L3/$r/runlist.log)" >> $LOG; exit 1
  fi
  echo "$(date -u +%FT%TZ) END $r" >> $LOG
  rm -f /tmp/fullL_$r.log
done
echo "$(date -u +%FT%TZ) FULL LIST COMPLETE" >> $LOG
