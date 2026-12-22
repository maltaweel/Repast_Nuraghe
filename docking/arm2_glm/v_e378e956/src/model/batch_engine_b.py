"""Seed-parallel batch runner for engine B (day-based, SCENARIOS 19-20).

Same shape as batch_engine_a.py: each PROCESS runs whole seeds (whole island per seed
via engine_b.simulate_island — the scalar engine), different processes take different
seeds (seeds[rank::n_ranks]); results identical to a one-process run of the same seed
by construction. One thread per process (the harness pins OMP/BLAS/MKL/NUMBA to 1).

Haul tables (SCENARIOS 19.6): the row's daybased.lit.haul selects the face-0 table.
base reads the frame columns; the variants read data/used/haul_<variant>.csv
(uid, k, C30, L_real_m). onsite=true hauls 0. The realistic rules take the mu 0.38
row and replace it (L > 1,000 m) by the mu 0.1 row (realistic) or the base mu 0.3
row (realistic_oxen); density and learning on; per-site quarry/dress/lift rules.

Outputs into NURAGHE_OUT_DIR (SCENARIOS 22 engine B columns):
- per_site_<seed>.csv; done_seed<seed>.npy (finish day per site, -1 unfinished);
- frag_seed<seed>.json island totals; summary.json (rank 0) with the run signature.

Run: NURAGHE_PARAMS=<resolved.yaml> NURAGHE_SEA_TABLE=<set> NURAGHE_OUT_DIR=<dir> \\
     mpirun -np K .venv/bin/python src/model/batch_engine_b.py [n_sites]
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

from model import engine_b as EB        # noqa: E402
from model import sites as S            # noqa: E402

COLUMNS = ["seed", "uid", "towers", "elapsed_h", "days", "builders", "n_blocks",
           "stone_kg", "n_coop", "n_splits", "n_helpers",
           "mh_total", "mh_transport", "mh_other", "mh_idle", "mh_help",
           "mh_helpers",
           "mh_quarry", "mh_dress", "mh_build", "mh_lift", "ox_h",
           "phase", "start_day"]

TABLES = {"mu0.1": "haul_mu01.csv", "mu0.38": "haul_mu038.csv",
          "mu0.05": "haul_mu005.csv", "mu0.5": "haul_mu05.csv",
          "buildstone": "haul_buildstone.csv",
          "buildstone_mu0.1": "haul_buildstone_mu01.csv",
          "complexfar": "haul_complexfar.csv"}


def load_face0(path: Path, uids) -> pd.DataFrame:
    t = pd.read_csv(path)
    t = t[t["k"] == 0].set_index("uid").reindex(uids)
    return t


def haul_arrays(p: dict, frame, shared_root: Path):
    """(haul_C, haul_L) per site for the row's daybased.lit.haul variant."""
    db = p.get("daybased", {}) or {}
    lit = db.get("lit", {}) or {}
    rules = db.get("lit_rules")
    uids = frame["uid"].to_numpy()
    if rules in ("realistic", "realistic_oxen"):
        t38 = load_face0(shared_root / "data/used/haul_mu038.csv", uids)
        C = t38["C30"].to_numpy(float, copy=True)
        L = t38["L_real_m"].to_numpy(float, copy=True)
        longm = L > 1000.0
        if longm.any():
            # OP240-B5 / SC:880: realistic long routes go to mu 0.1,
            # realistic_oxen to the mu 0.3 raster (frame C30), never the
            # season engine's rails C_site.
            repl = (load_face0(shared_root / "data/used/haul_mu01.csv", uids)
                    if rules == "realistic" else
                    frame.set_index("uid")[["C30", "L_real_m"]].reindex(uids))
            C[longm] = repl["C30"].to_numpy(float, copy=True)[longm]
            L[longm] = repl["L_real_m"].to_numpy(float, copy=True)[longm]
        if lit.get("onsite"):
            C[:] = 0.0
            L[:] = 0.0
        return C, L, rules
    haul = str(lit.get("haul", "base"))
    if haul in TABLES:
        t = load_face0(shared_root / "data/used" / TABLES[haul], uids)
        C = t["C30"].to_numpy(float, copy=True)
        L = t["L_real_m"].to_numpy(float, copy=True)
    else:
        # base (SCENARIOS.md 863): the mu 0.3 raster, C30 - C_site is the season
        # engine's rails rule (C01 > 1000 m), never the day-based base
        C = frame["C30"].fillna(frame["haul_flatm"]).to_numpy(float, copy=True)
        L = frame["L_real_m"].fillna(100.0).to_numpy(float, copy=True)
    if lit.get("onsite"):
        C[:] = 0.0
        L[:] = 0.0
    return C, L, None


def realistic_pulls(p: dict, frame, shared_root: Path) -> np.ndarray:
    """OP271 finding 5 / SC:857+880: per-site crew pull for the realistic rows,
    at the row's OWN friction: f_person_kgf / 0.38 (78.95 kg) on kept routes,
    the long-route mu when the mu 0.38 route length exceeds 1,000 m (0.1 ->
    300 kg realistic; 0.3 -> 100 kg realistic_oxen, where pull is inert since
    oxen crews are fixed at 2). Not the headline 100 kg."""
    db = p.get("daybased", {}) or {}
    uids = frame["uid"].to_numpy()
    L38 = load_face0(shared_root / "data/used/haul_mu038.csv",
                     uids)["L_real_m"].to_numpy(float, copy=True)
    trp = p["transport"]
    mu_long = 0.1 if db.get("lit_rules") == "realistic" else 0.3
    return np.where(L38 > 1000.0, trp["f_person_kgf"] / mu_long,
                    trp["f_person_kgf"] / 0.38)


def oxen_routes(p: dict, frame, shared_root: Path) -> np.ndarray:
    """OP297 X / SC:880-881: realistic_oxen yokes oxen only to routes over
    1,000 m - the same mu0.38 route raster that picks the long-route friction
    (OP271 finding 5). Under 1 km the site is human-dragged."""
    uids = frame["uid"].to_numpy()
    L38 = load_face0(shared_root / "data/used/haul_mu038.csv",
                     uids)["L_real_m"].to_numpy(float, copy=True)
    return L38 > 1000.0


def main():
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rank = comm.Get_rank()
    n_ranks = comm.Get_size()

    n_sites = int(sys.argv[1]) if len(sys.argv) > 1 else None
    params_file = os.environ.get("NURAGHE_PARAMS")
    p = yaml.safe_load(open(params_file).read()) if params_file else None
    sea_table = os.environ.get("NURAGHE_SEA_TABLE") or None
    out_dir = ROOT / "results" / "engine_b"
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

    db = p.get("daybased", {}) or {}
    lit = db.get("lit", {}) or {}
    if db.get("lit_rules") in ("realistic", "realistic_oxen"):
        lit["density"] = True
        lit["learning"] = True
        if db.get("lit_rules") == "realistic_oxen":
            lit["oxen"] = True
        # OP240-B5: persist the derived lit. `db.get("lit", {}) or {}` yields a
        # fresh dict when the row sets no daybased.lit, and the mutations were
        # discarded, so density/learning/oxen never reached the engines.
        db["lit"] = lit
    complexfar = str(lit.get("haul", "base")) == "complexfar"
    realistic = db.get("lit_rules") in ("realistic", "realistic_oxen")

    C, L, _ = haul_arrays(p, frame, ROOT.parent.resolve())
    # OP271 finding 5 / SC:857+880: realistic rows crew at the row's own
    # friction, per site, not the headline 100 kg
    pull_arr = realistic_pulls(p, frame, ROOT.parent.resolve()) if realistic \
        else None
    oxen_arr = oxen_routes(p, frame, ROOT.parent.resolve()) \
        if db.get("lit_rules") == "realistic_oxen" else None
    sea_on = p["sea"].get("sea_kn") is not None
    mode = frame["mode"].to_numpy() if "mode" in frame else np.array([""] * len(frame))
    trip_sea = np.where(sea_on & (mode == "sea") & np.isfinite(frame["trip_h"]),
                        frame["trip_h"], np.nan).astype(float)
    on_out = (frame["on_outcrop"].fillna(False).to_numpy(bool)
              if "on_outcrop" in frame else np.zeros(len(frame), bool))
    rules = None
    if realistic:
        # OP240-B5 / SC:880-884: the per-site rules are decided BEFORE the run
        # and threaded into build_site (they used to be computed in the output
        # loop, after simulate_island, and never reached it).
        t_arr = frame["towers"].to_numpy()
        qr_arr = np.where(on_out, "joints_low", "scree")
        dr_arr = np.where(t_arr == 1, "none", np.where(t_arr == 2, "webster", "fine"))
        lr_arr = np.where([str(t).startswith("Nuraghe a corridoio")
                           for t in frame["type"]], "lever", "stair")
        rules = (qr_arr, dr_arr, lr_arr)

    seeds = list(range(p["seeds"]["seeds"][0], p["seeds"]["seeds"][1] + 1))
    seeds = seeds[:int(os.environ.get("NURAGHE_SEED_LIMIT", 10 ** 9))]
    my_seeds = seeds[rank::n_ranks]

    import ctypes
    libc = ctypes.CDLL("libc.so.6")
    for seed in my_seeds:
        rows = []
        mh_tot_seed = []   # B4: per-site SC:942 mh_total for the island total
        sites = EB.simulate_island(p, seed, frame, C, L, trip_sea, rules=rules,
                                   pull=pull_arr, oxen_sites=oxen_arr)
        libc.malloc_trim(0)
        for i, s in enumerate(sites):
            row = frame.iloc[int(s.idx)]
            # OP240-B5: the per-site realistic rules now reach build_site
            # before the run (see the rules array above); the complexfar
            # off-outcrop scree rule was equally inert here and stays as the
            # audit scoped it (R073 agrees with the reference as run).
            # pool parts scale with the delivered pool share
            frac = 0.0 if s.pool_target <= 0 else min(1.0, s.pool_done / s.pool_target)
            pp = s.pool_parts or {}
            elapsed_days = (s.finish_day - s.start_day + 1) if s.finish_day > 0 else 0
            elapsed_h = ((elapsed_days - 1 + s.finish_frac) * float(
                p["time"]["hours_per_day"])) if s.finish_day > 0 else 0.0
            mh_total = (s.builders * elapsed_h + s.helper_hours + s.mh_help_walk)
            mh_tot_seed.append(mh_total)
            # OP240-B8 / SC:942-943: helper hours get their own column next to
            # the walk; the stage columns are literature-run only (empty
            # otherwise) and carry the learning factor the pool applied
            if lit:
                lfac = float(pp.get("learning_factor", 1.0))
                # SP-22 (addendum k): lift is undiscounted, so its column
                # carries no learning factor; quarry/dress/build do
                stage_cols = [round(float(pp.get(k, 0.0)) * frac * lfac, 1)
                              for k in ("quarry", "dress", "build")]
                stage_cols.append(round(float(pp.get("lift", 0.0)) * frac, 1))
            else:
                stage_cols = ["", "", "", ""]
            rows.append([seed, s.uid, int(s.towers), round(elapsed_h, 2),
                         int(elapsed_days), int(s.builders), len(s.masses),
                         round(float(s.total_mass), 1), int(s.coop.sum()),
                         int(s.n_splits), int(s.helpers),
                         round(mh_total, 1), round(s.mh_transport, 1),
                         round(s.pool_done, 1), round(s.mh_idle, 1),
                         round(s.mh_help_walk, 1), round(s.helper_hours, 1),
                         *stage_cols,
                         round(s.ox_h, 1),
                         int(s.phase) if p["time"]["phase_frac"] is not None else 0,
                         int(s.start_day)])
        pd.DataFrame(rows, columns=COLUMNS).to_csv(out_dir / f"per_site_{seed}.csv",
                                                   index=False)
        done = np.array([s.finish_day if s.finish_day > 0 else -1 for s in sites],
                        dtype=np.int64)
        np.save(out_dir / f"done_seed{seed}.npy", done)
        fin = [s.finish_day for s in sites if s.finish_day > 0]
        frag = {"seed": seed,
                "island_days": int(max(fin)) if fin else -1,
                "mean_days": float(np.mean(fin)) if fin else -1.0,
                "n_unfinished": int(sum(1 for s in sites if s.finish_day < 0)),
                "mh_transport": float(sum(s.mh_transport for s in sites)),
                "mh_pool": float(sum(s.pool_done for s in sites)),
                "mh_idle": float(sum(s.mh_idle for s in sites)),
                "mh_help": float(sum(s.mh_help_walk for s in sites)),
                "ox_h": float(sum(s.ox_h for s in sites)),
                # B4 (E4/SC:942): the island total is sum(mh_total) exactly -
                # builders x elapsed_h + helper hours + walk per site, idle
                # riding elapsed_h; idle is reported in its own column, never
                # as an extra term
                "total_mh": float(sum(mh_tot_seed))}
        (out_dir / f"frag_seed{seed}.json").write_text(json.dumps(frag, indent=1))
        print(f"[rank {rank}] seed {seed}: island {frag['island_days']} days, "
              f"{frag['total_mh']:,.0f} MH", flush=True)
        # per-rank peak RSS (VmHWM = the high-water mark since process start)
        try:
            with open("/proc/self/status") as _st:
                _hwm = next(l for l in _st if l.startswith("VmHWM")).split()[1]
            print(f"[rank {rank}] seed {seed}: peak RSS (VmHWM) "
                  f"{int(_hwm) / 1024:.0f} MB", flush=True)
        except (StopIteration, OSError, ValueError):
            pass
        # free this seed BEFORE the next builds (the old island used to stay
        # referenced through the next simulate call - the cross-seed growth)
        del sites, rows, done, fin, frag
        libc.malloc_trim(0)
    comm.Barrier()

    if rank == 0:
        frags = [json.loads(f.read_text())
                 for f in sorted(out_dir.glob("frag_seed*.json"),
                                 key=lambda x: int(x.stem.split("seed")[1]))]
        summary = {"seeds": [f["seed"] for f in frags], "n_ranks": n_ranks,
                   "island_days": [f["island_days"] for f in frags],
                   "mean_days": [f["mean_days"] for f in frags],
                   "n_unfinished": [f["n_unfinished"] for f in frags],
                   "mh_transport": [f["mh_transport"] for f in frags],
                   "mh_pool": [f["mh_pool"] for f in frags],
                   "mh_idle": [f["mh_idle"] for f in frags],
                   "mh_help": [f["mh_help"] for f in frags],
                   "ox_h": [f["ox_h"] for f in frags],
                   "total_mh": [f["total_mh"] for f in frags]}
        h = hashlib.sha256()   # chunked: same bytes as the one-DataFrame hash
        for i in range(0, len(summary["seeds"]), 10):
            chunk = [np.load(out_dir / f"done_seed{s}.npy")
                     for s in summary["seeds"][i:i + 10]]
            h.update(pd.DataFrame(chunk).to_csv(index=False,
                                                header=(i == 0)).encode())
        summary["run_signature"] = h.hexdigest()[:16]
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=1))
        print(f"engine B batch complete: {len(frags)} seeds on {n_ranks} ranks | "
              f"run signature {summary['run_signature']}", flush=True)
    comm.Barrier()


if __name__ == "__main__":
    main()
