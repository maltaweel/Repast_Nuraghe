#!/usr/bin/env python3
"""Subset test: run the model on the first N sites, seeds 1..k, and report sanity stats.

Usage: run_subset.py [N] [seeds]
"""
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from model import params as P
from model import sites as S
from model import simulate as SIM


def main():
    n_sites = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    p = P.load()
    frame_all = S.load_sites()
    print(f"frame: {len(frame_all)} sites; columns: {list(frame_all.columns)}")
    frame = frame_all.head(n_sites).reset_index(drop=True)
    on_out = np.zeros(len(frame), dtype=bool)  # refined below via the C30 floor
    # on-outcrop = route at mu 0.3 floored (C30 raw 0) or haul == 100
    on_out = (frame["haul_flatm"] <= 100).to_numpy()
    haul_C = frame["C_site"].fillna(frame["haul_flatm"]).to_numpy(dtype=float)
    haul_L = frame["L_real_m"].fillna(100.0).to_numpy(dtype=float)
    use_rails = frame["use_rails"].fillna(False).to_numpy(dtype=bool)
    coords = np.c_[frame["x"].to_numpy(), frame["y"].to_numpy()]  # real UTM 25832

    for seed in P.seeds(p)[:seeds]:
        t0 = time.time()
        out = SIM.simulate_island(p, seed, frame, on_out, haul_C, haul_L, use_rails, coords)
        dt = time.time() - t0
        print(f"seed {seed}: total_seasons={out['total_seasons']} total_mh={out['total_mh']:,.0f} "
              f"man_days={out['island_man_days']:,.0f} stages={ {k: round(v) for k, v in out['mh_by_stage'].items()} } "
              f"({dt:.1f}s)")


if __name__ == "__main__":
    main()
