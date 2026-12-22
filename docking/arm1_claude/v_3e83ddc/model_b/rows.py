"""The engine-B rows of RUN_LIST.tsv (overrides contain engine=daybased) as scenario dicts in the format that
scripts/runlist.py writes (name, run_id, cell, family, scenario, overrides, sea_tables). Parsing reuses
runlist.read_rows read-only. Used by the tests and by `python -m model_b.rows --out DIR` (smoke scenario files).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def daybased_rows():
    sys.path.insert(0, str(ROOT / "scripts"))
    import runlist  # noqa: E402  (read-only use of the parser)
    out = []
    for r in runlist.read_rows():
        for cell, pairs in r["cells"]:
            ov = dict(pairs)
            if ov.get("engine") != "daybased":
                continue
            out.append({"name": r["run_id"] + (f"__{cell}" if cell else ""), "run_id": r["run_id"],
                        "cell": cell or None, "family": r["family"], "scenario": cell or r["scenario"],
                        "overrides": {k: v for k, v in sorted(ov.items())},
                        "sea_tables": runlist.minputs.sea_sets_rel(r["sea_tables"], runlist._cfg())})  # D058
    return out


def write(outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    paths = []
    for s in daybased_rows():
        p = outdir / f"{s['name']}.yaml"
        p.write_text(yaml.safe_dump(s, sort_keys=False, allow_unicode=True))
        paths.append(p)
    return paths


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    for p in write(a.out):
        print(p)
