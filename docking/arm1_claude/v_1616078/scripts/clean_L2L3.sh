#!/bin/bash
# D064: checkpoint set with ADD-4 L2 + L3 ON (L1, L4 off), 8 procs, sequential; stops at the first failure.
cd "$(dirname "$0")/.."
LOG=logs/clean_L2L3.log
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMBA_NUM_THREADS=1
for r in R002 R008 R016 R019 R038 R007 R009 R053 HAUL10; do
  out=results/clean_L2L3/$r; eng=""; f=island_s22.json
  [ $r = R053 ] && eng="--engine b" && f=island_b.json
  echo "$(date -u +%FT%TZ) START $r" >> $LOG
  t0=$(date +%s)
  .venv313/bin/python scripts/run_seeds_parallel.py $eng --procs 8 --seeds 1 100 --scenario runs/L2L3_$r --out $out > $out.log 2>&1
  rc=$?; n=$(ls $out/seed_*/$f 2>/dev/null | wc -l)
  if [ $rc -ne 0 ] || [ "$n" -ne 100 ]; then echo "$(date -u +%FT%TZ) FAILED $r rc=$rc seeds=$n" >> $LOG; exit 1; fi
  cp $(ls $out/signature_w*.json | head -1) $out/signature.json
  echo "$(date -u +%FT%TZ) DONE $r wall $(( $(date +%s) - t0 )) s" >> $LOG
done
echo "$(date -u +%FT%TZ) L2L3 COMPLETE" >> $LOG
