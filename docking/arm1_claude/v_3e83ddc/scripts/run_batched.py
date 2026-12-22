"""D073 (the lead, 6 Nov): run one list row with its seeds split into consecutive launches of the seed runner
(fresh worker processes per launch) into ONE output folder, then the normal runlist summary/record path.

Why: engine-A levy rows keep ~86 MB per seed inside a worker process (memory only: D073 check, R145 seeds 9 and 17
byte-identical in fresh processes), so a 100-seed levy row exceeds the 10 GiB cap at any process count. Seeds are
independent (D039), so splitting the seed range across launches cannot change any per-seed file.

Mechanism: runlist.run_cell is used unchanged; only its call of scripts/run_seeds_parallel.py is replaced by N calls
over seed sub-ranges. After each launch the per-worker files are renamed with a _b<k> batch suffix
(signature_w0_b1.json, timing_w0_b1.json, worker_w0_b1.log, parallel_run_b1.json) so they survive the next launch;
run_cell's own globs (signature_w*.json, timing_w*.json) then see all batches. A merged parallel_run.json is written
(plan of every batch, wall = sum, sum_peak_rss_mb = the largest batch, since batches run one after another).

Usage: .venv313/bin/python scripts/run_batched.py R149 --batches 4 [--smoke N --seeds a b]
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runlist as R  # noqa: E402

_orig_call = subprocess.call


def make_batched_call(n_batches):
    def batched_call(cmd, **kw):
        if not (isinstance(cmd, list) and len(cmd) > 1 and str(cmd[1]).endswith("run_seeds_parallel.py")):
            return _orig_call(cmd, **kw)
        i = cmd.index("--seeds")
        lo, hi = int(cmd[i + 1]), int(cmd[i + 2])
        out = Path(cmd[cmd.index("--out") + 1])
        size = math.ceil((hi - lo + 1) / n_batches)
        log = kw.get("stdout")
        batches, rc_all = [], 0
        for k, b0 in enumerate(range(lo, hi + 1, size)):
            b1 = min(hi, b0 + size - 1)
            c = list(cmd)
            c[i + 1], c[i + 2] = str(b0), str(b1)
            if log is not None:
                log.write(f"{R._now()} D073 batch {k}: seeds {b0}-{b1}\n")
                log.flush()
            rc = _orig_call(c, **kw)
            for pat in ("signature_w*.json", "timing_w*.json", "worker_w*.log"):
                for f in sorted(out.glob(pat)):
                    if "_b" not in f.stem:
                        f.rename(f.with_name(f"{f.stem}_b{k}{f.suffix}"))
            pr_path = out / "parallel_run.json"
            pr = json.loads(pr_path.read_text()) if pr_path.exists() else {"all_ok": False}
            if pr_path.exists():
                pr_path.rename(out / f"parallel_run_b{k}.json")
            batches.append({"batch": k, "seeds": [b0, b1], "rc": rc, **pr})
            if rc != 0:
                rc_all = rc
                break
        first = batches[0]
        merged = {k: first.get(k) for k in ("procs", "thread_env", "python")}
        merged.update({
            "batched": f"D073: {len(batches)} consecutive launches of the seed runner",
            "batches": [{"batch": b["batch"], "seeds": b["seeds"], "rc": b["rc"], "wall_s": b.get("wall_s"),
                         "sum_peak_rss_mb": b.get("sum_peak_rss_mb"), "all_ok": b.get("all_ok")} for b in batches],
            "plan": [{**w, "batch": b["batch"]} for b in batches for w in b.get("plan", [])],
            "wall_s": round(sum(b.get("wall_s") or 0 for b in batches), 1),
            "sum_peak_rss_mb": max((b.get("sum_peak_rss_mb") or 0) for b in batches),
            "all_ok": rc_all == 0 and all(b.get("all_ok") for b in batches),
        })
        (out / "parallel_run.json").write_text(json.dumps(merged, indent=1))
        return rc_all
    return batched_call


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id")
    ap.add_argument("--batches", type=int, required=True)
    ap.add_argument("--procs", type=int, default=None)
    ap.add_argument("--seeds", nargs=2, type=int, default=[1, 100])
    ap.add_argument("--smoke", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    o = ap.parse_args(argv)
    if o.smoke is None and o.seeds != [1, 100]:
        sys.exit("full runs use seeds 1-100")
    r, cs = R._select(o.run_id, None)
    subprocess.call = make_batched_call(o.batches)
    ok = True
    for c in cs:
        ok &= bool(R.run_cell(c, o.procs, o.seeds, o.smoke, o.force))
    if o.smoke is None:
        R.write_status()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
