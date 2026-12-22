"""Seed-parallel batch runner (the lead's execution rule, 2026-11-04).

Each PROCESS runs WHOLE seeds (whole island per seed, one process per seed); different
processes take different seeds (seeds[rank::n_ranks]). Every seed is simulated by the
scalar engine (simulate.simulate_island) — the same code path as a one-process run — so
results are identical to a one-process run of the same seed by construction. Ranks write
per-seed fragments; rank 0 aggregates (src/aggregate.py).

Process count: chosen so the job stays inside the 8 GB cgroup cap (measured RSS per
rank ~0.5-0.7 GB; 12 ranks x 0.7 GB ~= 8.4 GB is too tight, so K = 10 default,
overridable with NURAGHE_RANKS).

Run: mpirun -np K .venv/bin/python src/model/batch_runner.py [n_sites]
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from model import params as P
from model import sites as S
from model import simulate as SIM

STAGES = SIM.STAGES


def run_seed(p, seed, frame, on_out, haul_C, haul_L, rails, coords):
    """One whole island seed on this process (scalar engine, unchanged code path)."""
    out = SIM.simulate_island(p, seed, frame, on_out, haul_C, haul_L, rails, coords)
    # per-site used man-hours = demand - remaining (exact, no extra tracking)
    rows = [(s.uid, *[s.demand[st_] - s.remaining[st_] for st_ in STAGES])
            for s in out["sites"]]
    per_site = pd.DataFrame(rows, columns=["uid"] + [f"mh_{s_}" for s_ in STAGES]).set_index("uid")
    return out, per_site


def main():
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rank = comm.Get_rank()
    n_ranks = comm.Get_size()

    n_sites = int(sys.argv[1]) if len(sys.argv) > 1 else None
    params_file = os.environ.get("NURAGHE_PARAMS")
    p = yaml.safe_load(open(params_file).read()) if params_file else P.load()
    sea_table = os.environ.get("NURAGHE_SEA_TABLE") or None
    out_dir_override = os.environ.get("NURAGHE_OUT_DIR")
    frame = S.load_sites(sea_table=sea_table)
    if n_sites:
        frame = frame.head(n_sites).reset_index(drop=True)
    n = len(frame)
    frame["uid_int"] = frame["uid_int"].astype(int)

    on_out = (frame["haul_flatm"] <= 100).to_numpy()
    haul_C = frame["C_site"].fillna(frame["haul_flatm"]).to_numpy(dtype=float)
    haul_L = frame["L_real_m"].fillna(100.0).to_numpy(dtype=float)
    rails = frame["use_rails"].fillna(False).to_numpy(dtype=bool)
    coords = np.c_[frame["x"].to_numpy(), frame["y"].to_numpy()]

    seeds = P.seeds(p)[:int(os.environ.get("NURAGHE_SEED_LIMIT", 10 ** 9))]
    my_seeds = seeds[rank::n_ranks]
    out_dir = ROOT / "results" / "headline"
    if out_dir_override:
        cand = Path(out_dir_override)
        out_dir = cand if cand.is_absolute() else ROOT / cand
    if rank == 0:
        out_dir.mkdir(parents=True, exist_ok=True)
    comm.Barrier()

    import ctypes
    libc = ctypes.CDLL("libc.so.6")
    for seed in my_seeds:
        out, per_site = run_seed(p, seed, frame, on_out, haul_C, haul_L, rails, coords)
        libc.malloc_trim(0)
        per_site.to_csv(out_dir / f"per_site_mh_seed{seed}.csv")
        np.save(out_dir / f"done_season_seed{seed}.npy", out["done_season"])
        frag = {"seed": seed, "total_seasons": out["total_seasons"],
                "mh_by_stage": {k: out["mh_by_stage"][k] for k in STAGES},
                "total_mh": float(sum(out["mh_by_stage"].values()))}
        (out_dir / f"frag_seed{seed}.json").write_text(json.dumps(frag, indent=1))
        print(f"[rank {rank}] seed {seed}: {out['total_seasons']} seasons, "
              f"{out['total_mh']:,.0f} MH", flush=True)
    comm.Barrier()

    if rank == 0:
        frags = []
        for f in sorted(out_dir.glob("frag_seed*.json")):
            frags.append(json.loads(f.read_text()))
        summary = {"seeds": [f["seed"] for f in frags], "n_ranks": n_ranks,
                   "total_seasons": [f["total_seasons"] for f in frags],
                   "mh_by_stage": {k: [f["mh_by_stage"][k] for f in frags] for k in STAGES},
                   "total_mh": [f["total_mh"] for f in frags]}
        import hashlib
        # signature: sha256 of the DataFrame CSV exactly as before, hashed in chunks
        # (one DataFrame of 100 arrays spiked rank 0 over the cap at the tail)
        h = hashlib.sha256()
        for i in range(0, len(summary["seeds"]), 10):
            chunk = [np.load(out_dir / f"done_season_seed{s}.npy")
                     for s in summary["seeds"][i:i + 10]]
            h.update(pd.DataFrame(chunk).to_csv(index=False,
                                                header=(i == 0)).encode())
        summary["run_signature"] = h.hexdigest()[:16]
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=1))
        np.save(out_dir / "done_season.npy",
                np.stack([np.load(out_dir / f"done_season_seed{s}.npy")
                          for s in summary["seeds"]]))
        print(f"batch complete: {len(frags)} seeds on {n_ranks} ranks | "
              f"run signature: {summary['run_signature']}", flush=True)
    comm.Barrier()


if __name__ == "__main__":
    main()
