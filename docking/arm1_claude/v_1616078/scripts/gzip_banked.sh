#!/usr/bin/env bash
# GO: the lead (6 Nov): all five per-seed files, finished rows only, nice 19, one row at a time.
# Gzips per-seed CSVs of finished rows under results/clean_L2L3 (run_record.json status "done" only, never the
# running row; checkpoint*/ and *_failed_oom/ are left alone). Per file: gzip -n -k, gzip -t, zcat|cmp vs the
# original, and only then the original is removed. Decompressed bytes are identical, so no result changes.
# A .gz left by the R135 -k test (07:3x) is verified the same way before its original goes; a .gz that fails is kept
# for inspection only if this sweep did not make it.
# MODE=traces -> helpers/trust/face_use only; MODE=all -> also sites.csv, sites_s22.csv and (engine B) sites_b.csv.
# LOOP=1 -> keep sweeping every 5 min for newly finished rows (sidecar for the live list).
set -uo pipefail
cd "$(dirname "$0")/.."
MODE=${MODE:-traces}
LOOP=${LOOP:-0}
LOG=logs/gzip_banked.log
case "$MODE" in
  traces) NAMES="helpers.csv trust.csv face_use.csv" ;;
  all)    NAMES="helpers.csv trust.csv face_use.csv sites.csv sites_s22.csv sites_b.csv" ;;  # sites_b.csv: engine B, the lead
  *) echo "MODE must be traces or all" >&2; exit 2 ;;
esac

done_rows() {
  find results/clean_L2L3 -name run_record.json | grep -E '^results/clean_L2L3/R[0-9]+(/[^/]+)?/run_record.json$' |
    while read -r r; do
      python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("status")=="done" else 1)' "$r" \
        && dirname "$r"
    done | sort
}

sweep() {
  local n=0 bad=0
  for d in $(done_rows); do
    ls "$d"/seed_*/*.csv >/dev/null 2>&1 || continue
    for name in $NAMES; do
      for f in "$d"/seed_*/"$name"; do
        [ -f "$f" ] || continue
        made=0
        if [ ! -e "$f.gz" ]; then nice -n 19 ionice -c3 gzip -n -k -6 "$f" && made=1; fi
        if [ -e "$f.gz" ] && nice -n 19 gzip -t "$f.gz" && cmp -s "$f" <(nice -n 19 zcat "$f.gz"); then
          rm -- "$f"; n=$((n+1))
        else
          [ "$made" = 1 ] && rm -f -- "$f.gz"
          bad=$((bad+1)); echo "$(date -u +%FT%TZ) VERIFY FAILED $f (original kept)" >> "$LOG"
        fi
      done
    done
  done
  echo "$(date -u +%FT%TZ) sweep MODE=$MODE gzipped $n files, failures $bad, results now $(du -sh results/clean_L2L3 | cut -f1)" >> "$LOG"
  [ "$bad" -eq 0 ]
}

if [ "$LOOP" = 1 ]; then
  # stops by itself after the sweep that follows FULL LIST COMPLETE, or when logs/gzip_banked.STOP exists (no kill)
  while true; do
    fin=0; grep -q "FULL LIST COMPLETE" logs/clean_full_L2L3.log && fin=1
    sweep || exit 1
    [ "$fin" = 1 ] && { echo "$(date -u +%FT%TZ) list complete, final sweep done, sidecar exits" >> "$LOG"; exit 0; }
    [ -e logs/gzip_banked.STOP ] && { echo "$(date -u +%FT%TZ) STOP file, sidecar exits" >> "$LOG"; exit 0; }
    sleep 300
  done
else
  sweep
fi
