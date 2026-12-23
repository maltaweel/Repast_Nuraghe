#!/usr/bin/env bash
# Tower-count sensitivity: prepare the variant configurations and prepared tables in a run folder, then run
# queue_towercount.tsv with code/run_queue.sh (one serialized chain, shared lock, memrun per entry, resumable).
# The run folder must be laid out as in the main README ("Run the queue") with a filled base cache
# outputs/caches/config_full_audited/ (incl. its sea tables). Every queue entry uses --fresh and its own outputs/<label>/.
#   usage: RUN=/path/to/run REPO=/path/to/Repast_Nuraghe DATA=/path/to/data PYTHON=/path/to/python \
#          bash reproducibility/revision/towercount/run_towercount.sh
set -euo pipefail
: "${RUN:?set RUN}" "${REPO:?set REPO}" "${DATA:?set DATA}" "${PYTHON:?set PYTHON}"
T=$REPO/reproducibility/revision/towercount
BASE=$RUN/outputs/caches/config_full_audited
[ -f "$BASE/sites_haul.csv" ] || { echo "base cache $BASE missing (README, Run the queue)"; exit 2; }
export PYTHONDONTWRITEBYTECODE=1
mkdir -p $RUN/configs $RUN/outputs/logs
for v in A B C; do
  sed "s|^data_dir: .*|data_dir: $DATA|" $T/configs/config_full_audited_tc$v.yaml > $RUN/configs/config_full_audited_tc$v.yaml
done
# prepared tables of the three variants (skipped if already built)
if [ ! -d $RUN/outputs/caches/config_full_audited_tcA ]; then
  $PYTHON -B $T/make_towercount_tables.py $DATA/sites/nurnet_nuraghi.shp $BASE $RUN/outputs/caches \
    > $RUN/outputs/logs/make_towercount_tables.txt
fi
# code/run_queue.sh reads $RUN/queue.tsv: do not overwrite another queue
Q=$(mktemp); sed -e "s|@RUN_DIR@|$RUN|g" -e "s|@PYTHON@|$PYTHON|g" $T/queue_towercount.tsv > $Q
if [ -e $RUN/queue.tsv ] && ! cmp -s $Q $RUN/queue.tsv; then
  echo "$RUN/queue.tsv exists and is another queue: use a separate run folder or move it aside"; rm -f $Q; exit 3
fi
mv $Q $RUN/queue.tsv
cd $RUN && NURAGHE_RUN_DIR=$RUN PYTHON=$PYTHON bash code/run_queue.sh
