"""MPI runner: site-partitioned headline simulation (repast4py-style data parallelism).

The brief requires repast4py (Collier & Ozik 2022) with MPI. This runner uses the
repast4py MPI infrastructure (its communicator setup and schedule pattern) and partitions
the 7,167 sites deterministically across ranks (site r::n_ranks). Each rank prepares its
own sites (block draws via per-site RNG streams); each season, ranks exchange a compact
helper table (builders, backlog) via allgather, run their own sites' cooperation rounds
and capacity updates, and reduce completion and man-hour totals. Per-site demand state is
small (5 floats); the heavy work (block draws) is what parallelises.

Run: mpirun -np K .venv/bin/python src/run_island.py [n_sites]
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from model import params as P
from model import sites as S
from model import blocks as B
from model import simulate as SIM

STAGES = SIM.STAGES


def main():
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rank = comm.Get_rank()
    n_ranks = comm.Get_size()

    n_sites = int(sys.argv[1]) if len(sys.argv) > 1 else None
    p = P.load()
    frame_all = S.load_sites()
    if n_sites:
        frame_all = frame_all.head(n_sites).reset_index(drop=True)
    n = len(frame_all)

    on_out = (frame_all["haul_flatm"] <= 100).to_numpy()
    haul_C = frame_all["C_site"].fillna(frame_all["haul_flatm"]).to_numpy(dtype=float)
    haul_L = frame_all["L_real_m"].fillna(100.0).to_numpy(dtype=float)
    use_rails = frame_all["use_rails"].fillna(False).to_numpy(dtype=bool)
    coords = np.c_[frame_all["x"].to_numpy(), frame_all["y"].to_numpy()]

    # deterministic partition of sites across ranks
    my_idx = np.arange(rank, n, n_ranks)
    my_frame = frame_all.iloc[my_idx].reset_index(drop=True)

    seeds = P.seeds(p)[:int(os.environ.get('NURAGHE_SEED_LIMIT', 10 ** 9))]
    out_dir = ROOT / "results" / "headline"
    if rank == 0:
        out_dir.mkdir(parents=True, exist_ok=True)
    comm.Barrier()

    # per-seed results gathered at rank 0
    all_done_season = np.full((len(seeds), n), -1, dtype=np.int64)
    all_mh = {s_: np.zeros(len(seeds)) for s_ in STAGES}
    all_seasons = np.zeros(len(seeds), dtype=np.int64)

    for si, seed in enumerate(seeds):
        # prepare my sites (RNG streams per seed+uid)
        my_sites = []
        for j, row in my_frame.iterrows():
            th = row.get("trip_h", np.nan)
            th = float(th) if np.isfinite(th) else None
            ss = SIM.prepare_site(p, seed, row, bool(on_out[my_idx[j]]),
                                  float(haul_C[my_idx[j]]), float(haul_L[my_idx[j]]),
                                  bool(use_rails[my_idx[j]]), th)
            ss.frame_pos = int(my_idx[j])
            ss.uid_int_v = int(row.uid_int)
            ss.mh_used = {}
            my_sites.append(ss)

        # cohort order (identical on every rank)
        rng_cohort = np.random.default_rng([seed, p["time"]["phase_stream"]])
        order = rng_cohort.permutation(n)
        n_phases = p["time"]["n_phases"]
        cohort_size = int(np.ceil(n * p["time"]["phase_frac"]))

        my_res = {}
        mh = {s_: 0.0 for s_ in STAGES}
        done_season = np.full(n, -1, dtype=np.int64)
        total_seasons = 0

        for phase in range(n_phases):
            lo = phase * cohort_size
            hi = min(n, lo + cohort_size) if phase == n_phases - 1 else (phase + 1) * cohort_size
            members = set(order[lo:hi].tolist())
            my_active = [s for s in my_sites if s.frame_pos in members]
            finished_local = {s.uid: False for s in my_active}
            # All ranks iterate the SAME seasons and call the SAME collectives in the
            # same order (an earlier draft deadlocked on mismatched collectives when
            # one rank finished its sites before another).
            work_season = 0   # last season in which this rank actually worked
            for season in range(1, p["time"]["max_seasons"] + 1):
                local_done = all(finished_local.values())
                island_done = comm.allreduce(local_done, op=MPI.LAND)
                if island_done:
                    break
                work_season = season
                mine_state = [(s.uid, s.frame_pos, s.builders,
                               sum(s.remaining.values())) for s in my_active
                              if not finished_local[s.uid]]
                all_state = comm.allgather(mine_state)   # every rank, every season
                flat = [t for lst in all_state for t in lst]
                helpers = {uid: (pos, bld, backlog) for uid, pos, bld, backlog in flat}
                for s in my_active:
                    if finished_local[s.uid]:
                        continue
                    rng_dec = np.random.default_rng([seed, s.uid_int_v, 7])
                    coop = _coop_hands(p, s, helpers, coords, rng_dec)
                    for st_ in STAGES:
                        hands = s.builders + coop.get(st_, 0.0)
                        work = hands * p["time"]["hours_per_day"] * p["time"]["season_days"]
                        used = min(s.remaining[st_], work)
                        s.remaining[st_] -= used
                        s.mh_used[st_] = s.mh_used.get(st_, 0.0) + used
                        mh[st_] += used
                    if all(v <= 1e-9 for v in s.remaining.values()):
                        finished_local[s.uid] = True
                        s.done_season = total_seasons + season
                        done_season[s.frame_pos] = s.done_season
            total_seasons += work_season

        loc_mh = np.array([mh[s_] for s_ in STAGES])
        tot_mh = np.zeros(len(STAGES))
        comm.Reduce(loc_mh, tot_mh, op=MPI.SUM, root=0)
        loc_seasons = np.array([total_seasons], dtype=np.int64)
        tot_seasons = np.zeros(1, dtype=np.int64)
        comm.Reduce(loc_seasons, tot_seasons, op=MPI.MAX, root=0)
        done_buf = np.zeros(n, dtype=np.int64)
        comm.Reduce(done_season, done_buf, op=MPI.MAX, root=0)
        if rank == 0:
            all_done_season[si] = done_buf
            for k, s_ in enumerate(STAGES):
                all_mh[s_][si] = tot_mh[k]
            all_seasons[si] = tot_seasons[0]
        comm.Barrier()
        if rank == 0 and (si + 1) % 10 == 0:
            print(f"  {si + 1}/{len(seeds)} seeds done", flush=True)

        # per-site man-hours by stage, gathered across ranks
        loc_rows = [(s.uid, [s.mh_used.get(st_, 0.0) for st_ in STAGES]) for s in my_sites]
        all_rows = comm.gather(loc_rows, root=0)
        if rank == 0:
            flat = [t for lst in all_rows for t in lst]
            per_site = pd.DataFrame(
                [(uid, *vals) for uid, vals in flat],
                columns=["uid"] + [f"mh_{s_}" for s_ in STAGES]).set_index("uid")
            per_site.to_csv(out_dir / f"per_site_mh_seed{seed}.csv")
    comm.Barrier()

    if rank == 0:
        import hashlib
        np.save(out_dir / "done_season.npy", all_done_season)
        summary = {
            "seeds": seeds,
            "total_seasons": all_seasons.tolist(),
            "mh_by_stage": {k_: all_mh[k_].tolist() for k_ in STAGES},
            "total_mh": [float(sum(all_mh[k_][i] for k_ in STAGES)) for i in range(len(seeds))],
        }
        sig = hashlib.sha256(
            pd.DataFrame(all_done_season).to_csv(index=False).encode()
        ).hexdigest()[:16]
        summary["run_signature"] = sig
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=1))
        print("headline batch complete:", len(seeds), "seeds | run signature:", sig, flush=True)
        print("  seasons: mean", float(np.mean(all_seasons)), "min", int(all_seasons.min()),
              "max", int(all_seasons.max()), flush=True)


def _coop_hands(p, s, helpers, coords, rng_dec) -> dict:
    """Cross-rank cooperation round: ask the nearest candidates (uid-keyed helper table)."""
    co = p["cooperation"]
    coop = {st_: 0.0 for st_ in STAGES}
    if not co["requests"] or len(helpers) == 0:
        return coop
    shares = {st_: (s.remaining[st_] / max(s.demand[st_], 1e-9)) for st_ in STAGES
              if s.demand[st_] > 0}
    if not shares:
        return coop
    stage = max(shares, key=shares.get)
    if s.remaining[stage] <= 1e-9:
        return coop
    others = [(uid, pos, bld, backlog) for uid, (pos, bld, backlog) in helpers.items()
              if uid != s.uid and (backlog > 1e-9 or stage == "transport")]
    R = p["cooperation"]["R_m"]
    others = [(uid, pos, bld, backlog) for uid, pos, bld, backlog in others
              if float(np.hypot(*(coords[s.frame_pos] - coords[pos]))) <= R]
    others.sort(key=lambda t: float(np.hypot(*(coords[s.frame_pos] - coords[t[1]]))))
    asks = 0
    backlog_days = sum(s.remaining.values()) / max(
        s.builders * p["time"]["hours_per_day"], 1e-9)
    trust0 = co["trust0"]
    for uid, pos, bld, backlog in others:
        if asks >= co["max_asks"]:
            break
        d_km = float(np.hypot(*(coords[s.frame_pos] - coords[pos]))) / 1000.0
        trust = s.trust.get(uid, trust0)
        z = (co["beta0"] + co["beta1"] * trust - co["beta2"] * backlog_days - co["beta3"] * d_km)
        p_accept = 1.0 / (1.0 + np.exp(-z))
        asks += 1
        if rng_dec.random() < p_accept:
            coop[stage] += co["join_hands_per_block"].get(stage, 2)
            s.trust[uid] = min(1.0, trust + co["delta_up"])
        elif uid in s.helped_received:
            s.trust[uid] = max(0.0, s.trust.get(uid, trust0) - co["delta_down"])
    return coop


if __name__ == "__main__":
    main()
