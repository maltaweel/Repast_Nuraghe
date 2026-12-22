"""Seed-parallel batch runner for engine A v2 (the lead's execution rule).

Same shape as batch_runner.py: each PROCESS runs whole seeds (whole island per seed via
simulate_island — the scalar engine), different processes take different seeds
(seeds[rank::n_ranks]); results identical to a one-process run of the same seed by
construction. One thread per process (the harness pins OMP/BLAS/MKL/NUMBA to 1).

Outputs into NURAGHE_OUT_DIR:
- per_site_<seed>.csv: SCENARIOS.md 22 engine A columns per site;
- done_seed<seed>.npy: finish season per site (-1 unfinished);
- frag_seed<seed>.json: island totals for the seed;
- summary.json (rank 0) with the run signature.

Run: NURAGHE_PARAMS=<resolved.yaml> NURAGHE_SEA_TABLE=<set> NURAGHE_OUT_DIR=<dir> \\
     mpirun -np K .venv/bin/python src/model/batch_engine_a.py [n_sites]
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from model import engine_a as EA          # noqa: E402
from model import sites as S              # noqa: E402

COLUMNS = ["seed", "uid", "towers", "builders",
           "mh_total", "mh_own", "mh_received", "mh_given",
           "mh_quarry", "mh_dress", "mh_transport", "mh_build", "mh_lift",
           "mh_setup", "mh_track", "mh_walk",
           "start_season", "finish_season", "tonnes", "phase",
           # R1: day columns (days = seasons x season_days); R7: SCENARIOS 22
           "start_day", "finish_day",
           "face", "face_region", "sea_use", "n_allies",
           "strategy_relay", "strategy_req_quarry", "strategy_req_dress",
           "strategy_req_build", "strategy_track",
           "help_quarry", "help_dress", "help_transport", "help_build",
           "help_lift", "n_pieces", "n_splits"]

# SCENARIOS 22: switch columns appear only where the switch is on
SWITCH_COLS = (("found", "mh_found"), ("maintenance", "mh_repair"),
               ("fill", "mh_fillcarry"), ("lintel", "mh_lintel"),
               ("masons", "mh_masons"))


def extra_columns(p: dict | None) -> list[str]:
    sw = (p or {}).get("switch", {}) or {}
    return [col for key, col in SWITCH_COLS if sw.get(key)]


def rows_for(res: dict, ctx, seed: int, season_days: int,
             ekeys: list[str]) -> list[list]:
    """Per-site output rows for one seed's island result. Sites whose cohort never
    spawned sit in res["comms"] as None (done_seed npy already carries -1 for
    them); they get a zero/-1 row so the per_site CSV keeps one row per site."""
    rows = []
    for i, c in enumerate(res["comms"]):
        if c is None:
            row = [seed, ctx.uids[i], int(ctx.towers[i]), 0,
                   0.0, 0.0, 0.0, 0.0,
                   0.0, 0.0, 0.0, 0.0, 0.0,
                   0.0, 0.0, 0.0,
                   -1, -1, 0.0, "",
                   -season_days, -season_days,
                   -1, -1, 0, 0,
                   0.0, -1, -1, -1, 0,
                   0.0, 0.0, 0.0, 0.0, 0.0,
                   0, 0]
            if ekeys:
                row += [0.0] * len(ekeys)
            rows.append(row)
            continue
        m = c.mh
        row = [seed, ctx.uids[c.idx], int(ctx.towers[c.idx]), c.builders,
               m["total"], m["own"], m["received"], m["given"],
               m["quarry"], m["dress"], m["transport"], m["build"], m["lift"],
               m["setup"], m["track"], m["walk"],
               c.started, c.finished, c.tonnes, c.phase,
               # R1: days = seasons x season_days (report the FIRST finish)
               c.started * season_days,
               (c.finished_first * season_days if c.finished_first > 0
                else -season_days),
               # R7: SCENARIOS 22 strategy/output columns
               c.act.get("face", -1),
               (c.faces[c.act["face"]].region
                if 0 <= c.act.get("face", -1) < len(c.faces) else -1),
               int(bool(c.faces[c.act["face"]].sea)
                   if 0 <= c.act.get("face", -1) < len(c.faces) else 0),
               len(c.allies_now),
               c.act.get("relay", 0.0), c.act.get("req_quarry", -1),
               c.act.get("req_dress", -1), c.act.get("req_build", -1),
               c.act.get("track", 0),
               m.get("help_quarry", 0.0), m.get("help_dress", 0.0),
               m.get("help_transport", 0.0), m.get("help_build", 0.0),
               m.get("help_lift", 0.0),
               int(sum(c.pieces_of.values())),
               int(sum(int(n) for n in getattr(c, "_land_cuts", []))
                   + int(sum(c.tower_cuts.values())))]
        if ekeys:
            row += [m.get(k, 0.0) for k in ekeys]
        rows.append(row)
    return rows


def main():
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rank = comm.Get_rank()
    n_ranks = comm.Get_size()

    n_sites = int(sys.argv[1]) if len(sys.argv) > 1 else None
    params_file = os.environ.get("NURAGHE_PARAMS")
    p = yaml.safe_load(open(params_file).read()) if params_file else None
    sea_table = os.environ.get("NURAGHE_SEA_TABLE") or None
    out_dir = ROOT / "results" / "engine_a"
    if os.environ.get("NURAGHE_OUT_DIR"):
        cand = Path(os.environ["NURAGHE_OUT_DIR"])
        out_dir = cand if cand.is_absolute() else ROOT / cand
    if rank == 0:
        out_dir.mkdir(parents=True, exist_ok=True)
    comm.Barrier()

    frame = S.load_sites(sea_table=sea_table)
    sites_env = os.environ.get("NURAGHE_SITES")
    if sites_env:   # single_site runs (SCENARIOS.md 18)
        keep = [u.strip() for u in sites_env.split(",") if u.strip()]
        frame = frame[frame["uid"].isin(keep)].reset_index(drop=True)
    if n_sites:
        frame = frame.head(n_sites).reset_index(drop=True)
    frame["uid_int"] = frame["uid_int"].astype(int)
    ctx = EA.Context(p, frame)

    seeds = list(range(p["seeds"]["seeds"][0], p["seeds"]["seeds"][1] + 1))
    seeds = seeds[:int(os.environ.get("NURAGHE_SEED_LIMIT", 10 ** 9))]
    my_seeds = seeds[rank::n_ranks]

    import ctypes
    libc = ctypes.CDLL("libc.so.6")
    ecols = extra_columns(p)             # hoisted: per-row constants, not per seed
    ekeys = [col[3:] for key, col in SWITCH_COLS if col in ecols]
    for seed in my_seeds:
        res = EA.simulate_island(p, seed, ctx)
        season_days = int(p["time"]["season_days"])
        rows = rows_for(res, ctx, seed, season_days, ekeys)
        pd.DataFrame(rows, columns=COLUMNS + ecols).to_csv(
            out_dir / f"per_site_{seed}.csv", index=False)
        np.save(out_dir / f"done_seed{seed}.npy", res["done_season"])
        frag = {"seed": seed,
                "total_seasons": res["total_seasons"],
                "repair_tail_seasons": float(
                    res.get("repair_tail_seasons", 0.0)),
                "mh_by_stage": res["mh_by_stage"],
                # R2: island total_mh = sum of the per-site mh_total column
                # never-started sites sit in comms as None: guard every read
                # (their rows are zero/-1 in per_site; done npy carries -1)
                "total_mh": float(sum(c.mh["total"] for c in res["comms"]
                                      if c is not None)),
                "mh_walk": float(sum(c.mh["walk"] for c in res["comms"]
                                     if c is not None)),
                "mh_setup": float(sum(c.mh["setup"] for c in res["comms"]
                                      if c is not None)),
                "mh_track": float(sum(c.mh["track"] for c in res["comms"]
                                      if c is not None)),
                "mh_received": float(sum(c.mh["received"] for c in res["comms"]
                                         if c is not None)),
                "n_unfinished": int(sum(1 for c in res["comms"]
                                        if c is None or c.finished < 0)),
                "island_years_p95": float(res["island_years_p95"]),
                "relay_share_chosen": float(res["relay_share_chosen"]),
                "relay_share_made": float(res["relay_share_made"]),
                "mh_relay_leg1": float(res.get("mh_relay_leg1", 0.0)),
                "mh_relay_leg2": float(res.get("mh_relay_leg2", 0.0)),
                "ceiling_binding": bool(res["ceiling_binding"])}
        (out_dir / f"frag_seed{seed}.json").write_text(json.dumps(frag, indent=1))
        print(f"[rank {rank}] seed {seed}: {res['total_seasons']} seasons, "
              f"{res['total_mh']:,.0f} MH", flush=True)
        del res, rows        # OP070: free the island before the next seed runs
        libc.malloc_trim(0)
        # per-rank peak RSS (VmHWM = the high-water mark since process start)
        try:
            with open("/proc/self/status") as _st:
                _hwm = next(l for l in _st if l.startswith("VmHWM")).split()[1]
            print(f"[rank {rank}] seed {seed}: peak RSS (VmHWM) "
                  f"{int(_hwm) / 1024:.0f} MB", flush=True)
        except (StopIteration, OSError, ValueError):
            pass
    comm.Barrier()

    if rank == 0:
        frags = [json.loads(f.read_text())
                 for f in sorted(out_dir.glob("frag_seed*.json"),
                                 key=lambda x: int(x.stem.split("seed")[1]))]
        summary = {"seeds": [f["seed"] for f in frags], "n_ranks": n_ranks,
                   "total_seasons": [f["total_seasons"] for f in frags],
                   "repair_tail_seasons": [f.get("repair_tail_seasons", 0.0)
                                           for f in frags],
                   "mh_by_stage": {k: [f["mh_by_stage"][k] for f in frags]
                                   for k in frags[0]["mh_by_stage"]},
                   "total_mh": [f["total_mh"] for f in frags],
                   "n_unfinished": [f["n_unfinished"] for f in frags],
                   "island_years_p95": [f["island_years_p95"] for f in frags],
                   "relay_share_chosen": [f["relay_share_chosen"] for f in frags],
                   "relay_share_made": [f["relay_share_made"] for f in frags],
                   "mh_relay_leg1": [f.get("mh_relay_leg1", 0.0) for f in frags],
                   "mh_relay_leg2": [f.get("mh_relay_leg2", 0.0) for f in frags],
                   "ceiling_binding": [f["ceiling_binding"] for f in frags]}
        h = hashlib.sha256()   # chunked: same bytes as the one-DataFrame hash
        for i in range(0, len(summary["seeds"]), 10):
            chunk = [np.load(out_dir / f"done_seed{s}.npy")
                     for s in summary["seeds"][i:i + 10]]
            h.update(pd.DataFrame(chunk).to_csv(index=False,
                                                header=(i == 0)).encode())
        summary["run_signature"] = h.hexdigest()[:16]
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=1))
        print(f"engine A batch complete: {len(frags)} seeds on {n_ranks} ranks | "
              f"run signature {summary['run_signature']}", flush=True)
    comm.Barrier()


if __name__ == "__main__":
    main()
