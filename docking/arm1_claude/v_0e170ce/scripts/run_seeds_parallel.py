"""D039 seed-parallel runner: P independent single-process workers, each running whole seeds over the
whole island (no MPI split of a seed's sites). Seeds are dealt in contiguous blocks.

Usage: .venv/bin/python scripts/run_seeds_parallel.py --procs P --seeds 1 100 --scenario S --out DIR
       [--config config.yaml] [--params data/inputs/params/parameters_headline.yaml]
Each worker: python -m model.run ... --seeds a b --tag wK  (a one-process MPI world, so results equal a
1-rank run of the same seed). Writes DIR/parallel_run.json with the plan, wall time and per-worker peak RSS.
"""
import argparse, json, resource, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# D048 (the lead's execution rule): one CPU thread per process, so N processes use N cores.
THREAD_ENV = {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "NUMBA_NUM_THREADS": "1"}


def blocks(first, last, p):
    seeds = list(range(first, last + 1))
    n = len(seeds); k, r = divmod(n, p); out, i = [], 0
    for w in range(p):
        m = k + (1 if w < r else 0)
        if m:
            out.append((seeds[i], seeds[i + m - 1])); i += m
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--procs", type=int, required=True)
    ap.add_argument("--seeds", nargs=2, type=int, required=True)
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--params", default="data/inputs/params/parameters_headline.yaml")
    ap.add_argument("--engine", choices=("a", "b"), default="a",
                    help="b = engine B (model_b.run, SCENARIOS.md 19); --scenario is then a scenario YAML path "
                         "or a name under scenarios/ (D050)")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    plan = blocks(a.seeds[0], a.seeds[1], a.procs)
    py = sys.executable  # workers use the runner's own interpreter (D054: .venv313 for the clean set)
    if a.engine == "b":  # D050: a scenario YAML path, or a name under scenarios/ (e.g. runs/R056)
        sp = Path(a.scenario)
        scen_b = sp if sp.suffix == ".yaml" and (ROOT / sp).exists() else ROOT / "scenarios" / f"{a.scenario}.yaml"
        if not (ROOT / scen_b).exists():
            sys.exit(f"engine b: scenario file {scen_b} not found")
    t0 = time.time(); procs = []
    for w, (s0, s1) in enumerate(plan):
        log = open(out / f"worker_w{w}.log", "w")
        if a.engine == "b":
            cmd = ["/usr/bin/env", "bash", "-c",
                   f'{py} -c "import resource,runpy,sys; sys.argv=[\'model_b.run\']+sys.argv[1:]; '
                   f'import atexit; atexit.register(lambda: print(\'PEAK_RSS_KB\', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)); '
                   f'runpy.run_module(\'model_b.run\', run_name=\'__main__\')" '
                   f'--config {a.config} --params {a.params} --scenario-yaml {scen_b} --seeds {s0} {s1} --out {a.out} --tag w{w}']
        else:
            cmd = ["/usr/bin/env", "bash", "-c",
               f'{py} -c "import resource,runpy,sys; sys.argv=[\'model.run\']+sys.argv[1:]; '
               f'import atexit; atexit.register(lambda: print(\'PEAK_RSS_KB\', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)); '
               f'runpy.run_module(\'model.run\', run_name=\'__main__\')" '
               f'--config {a.config} --params {a.params} --scenario {a.scenario} --seeds {s0} {s1} --out {a.out} --tag w{w}']
        procs.append((w, s0, s1, subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                                      env={**__import__("os").environ, **THREAD_ENV}), log))
    res = []
    for w, s0, s1, pr, log in procs:
        rc = pr.wait(); log.close()
        txt = (out / f"worker_w{w}.log").read_text()
        rss = [int(l.split()[1]) for l in txt.splitlines() if l.startswith("PEAK_RSS_KB")]
        res.append({"worker": w, "seeds": [s0, s1], "exit": rc, "peak_rss_mb": round(rss[-1] / 1024, 1) if rss else None})
    wall = time.time() - t0
    _ver = subprocess.run([py, "-c", "import sys,numpy,scipy,pandas,repast4py,mpi4py;print(sys.version.split()[0],numpy.__version__,scipy.__version__,pandas.__version__,repast4py.__version__,mpi4py.__version__)"],
                          capture_output=True, text=True).stdout.split()
    summ = {"procs": a.procs, **({"engine": "b"} if a.engine == "b" else {}), "thread_env": THREAD_ENV,
            "python": dict(zip(["python", "numpy", "scipy", "pandas", "repast4py", "mpi4py"], _ver)), "plan": res, "wall_s": round(wall, 1),
            "sum_peak_rss_mb": round(sum(r["peak_rss_mb"] or 0 for r in res), 1),
            "all_ok": all(r["exit"] == 0 for r in res)}
    (out / "parallel_run.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ))
    sys.exit(0 if summ["all_ok"] else 1)


if __name__ == "__main__":
    main()
