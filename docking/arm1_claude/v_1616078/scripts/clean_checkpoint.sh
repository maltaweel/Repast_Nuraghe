#!/bin/bash
# D061: checkpoint set on the fixed code (add4 flags OFF), 8 processes, sequential rows; stops at the first failure.
cd "$(dirname "$0")/.."
LOG=logs/clean_checkpoint.log
PY=.venv313/bin/python
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMBA_NUM_THREADS=1
while pgrep -f "release_r3.*run_seeds_parallel|runlist.py run R0" >/dev/null; do sleep 15; done
echo "$(date -u +%FT%TZ) debug batch idle; checkpoint starts" >> $LOG
direct () {  # name tree scenario out
  local name=$1 tree=$2 scen=$3 out=$4 pyx=$5
  echo "$(date -u +%FT%TZ) START $name" >> $LOG
  local t0=$(date +%s)
  (cd $tree && $pyx scripts/run_seeds_parallel.py --procs 8 --seeds 1 100 --scenario runs/$scen --out $out) > /tmp/ckpt_$name.log 2>&1
  local rc=$?; local n=$(ls -d $out/seed_*/island_s22.json 2>/dev/null | wc -l)
  if [ $rc -ne 0 ] || [ "$n" -ne 100 ]; then echo "$(date -u +%FT%TZ) FAILED $name rc=$rc seeds=$n (see /tmp/ckpt_$name.log)" >> $LOG; exit 1; fi
  cp $(ls $out/signature_w*.json | head -1) $out/signature.json
  echo "$(date -u +%FT%TZ) DONE $name wall $(( $(date +%s) - t0 )) s" >> $LOG
}
for r in R002 R008 R016 R019 R038 R007 R009 R053; do
  echo "$(date -u +%FT%TZ) START $r" >> $LOG
  $PY scripts/runlist.py run $r --procs 8 > /tmp/ckpt_$r.log 2>&1
  rc=$?; tail -3 /tmp/ckpt_$r.log >> $LOG
  if [ $rc -ne 0 ] || grep -q "FAILED" /tmp/ckpt_$r.log; then echo "$(date -u +%FT%TZ) FAILED $r" >> $LOG; exit 1; fi
  echo "$(date -u +%FT%TZ) END $r" >> $LOG
done
direct HAUL10 $PWD HAUL10 $PWD/results/clean/HAUL10 $PWD/.venv313/bin/python
direct R002_pre_add4 $PWD/release_pre_add4 R002 $PWD/results/clean/R002_pre_add4 $PWD/release_pre_add4/.venv/bin/python
echo "$(date -u +%FT%TZ) CHECKPOINT COMPLETE" >> $LOG
