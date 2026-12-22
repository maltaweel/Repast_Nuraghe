"""Checkpoint set driver: rows in parallel waves within the 8 GB cap.

Wave 1: R002, R008, R016  (3 engine A ranks each)
Wave 2: R019, R038, R007  (3 ranks each)
Wave 3: R009, HAUL10 (3 ranks) + R053 (engine B, 2 ranks)

Usage: .venv/bin/python src/checkpoint_driver.py <wave>
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402

import run_harness as RH  # noqa: E402

HAUL10_SEA = "data/inputs/sea_sets_v15b_haul10/headline/sites_haul_sea2kn.csv"

WAVES = {
    1: [("R002", 3), ("R008", 3), ("R016", 3)],
    2: [("R019", 3), ("R038", 3), ("R007", 3)],
    3: [("R009", 3), ("HAUL10", 3), ("R038", 3)],
    4: [("R053", 5)],
}


def haul10_row(df: pd.DataFrame) -> pd.Series:
    r = df[df["run_id"] == "R002"].iloc[0].copy()
    r["run_id"] = "RHAUL10"
    r["overrides"] = "transport.min_haul_flatm=10"
    r["sea_tables"] = HAUL10_SEA
    r["notes"] = "HAUL10 sensitivity: R002 headline with min_haul_flatm=10"
    return r


def main() -> None:
    wave = int(sys.argv[1])
    df = RH.load_list()
    procs = []
    for rid, ranks in WAVES[wave]:
        if rid == "HAUL10":
            r = df[df["run_id"] == "R002"].iloc[0].copy()
            r["run_id"] = "RHAUL10"
            r["overrides"] = "transport.min_haul_flatm=10"
            r["sea_tables"] = HAUL10_SEA
            r["notes"] = "HAUL10 sensitivity: R002 with min_haul_flatm=10"
            engine = "v2"
        else:
            r = df[df["run_id"] == rid].iloc[0]
            engine = "b" if "engine=" in (r["overrides"] or "") else "v2"
        log = open(ROOT / f"results/bench/ckpt_{rid}.log", "w")
        code = (
            "import sys; sys.path.insert(0, 'src')\n"
            "import pandas as pd\n"
            "import run_harness as RH\n"
            "df = RH.load_list()\n"
            f"row = df[df['run_id'] == '{'R002' if rid == 'HAUL10' else rid}']"
            ".iloc[0].copy()\n"
            + (f"row['run_id'] = 'RHAUL10'\n"
               f"row['overrides'] = 'transport.min_haul_flatm=10'\n"
               f"row['sea_tables'] = '{HAUL10_SEA}'\n"
               f"row['notes'] = 'HAUL10 sensitivity: R002 with min_haul_flatm=10'\n"
               if rid == "HAUL10" else "")
            + f"RH.run_row(row, n_ranks={ranks}, engine='{engine}')\n"
        )
        env = {**os.environ, **RH.THREAD_ENV,
               "NURAGHE_PARAMS": str((ROOT / "../data/inputs/params/"
                                      "parameters_headline.yaml").resolve())}
        p = subprocess.Popen([str(ROOT / ".venv/bin/python"), "-c", code],
                             cwd=ROOT, env=env, stdout=log, stderr=log)
        procs.append((rid, p))
        print(f"[wave {wave}] launched {rid} at {ranks} ranks (pid {p.pid})",
              flush=True)
    fail = []
    for rid, p in procs:
        rc = p.wait()
        print(f"[wave {wave}] {rid} finished rc={rc}", flush=True)
        if rc != 0:
            fail.append(rid)
    if fail:
        print(f"[wave {wave}] FAILED: {fail}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
