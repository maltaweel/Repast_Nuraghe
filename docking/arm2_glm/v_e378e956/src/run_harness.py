#!/usr/bin/env python3
"""Run-list harness: parses RUN_LIST.tsv, applies per-row overrides, executes cells,
reports per run (run_id, wall, processes, output folder).

Commands:
  plan              classify rows: runnable on the current engine vs needs new code
  run R001[,R002]   run specific rows (each cell = 100 seeds via the seed-parallel runner)
  queue             run every not-done row the current engine supports, in run_id order
  list              family summary + done rows

Overrides are applied to a deep copy of parameters_headline.yaml; values are parsed with
YAML typing (none -> null, true/false, [a,b] lists, {k:v} dicts, nested section.key
paths). Multi-cell rows: `COMMON{a; b} || cell{c} || ...` — each cell runs separately
with COMMON + its own overrides. Derived values recomputed after overrides
(model.params.finalize; the file's own derived constants stay canonical unless their
inputs are overridden, D-030).

Execution env (the lead's rule, 2026-11-04): one CPU thread per process
(OMP/OPENBLAS/MKL/NUMBA_NUM_THREADS=1); seeds 1-100; seed-parallel within the cap
(NURAGHE_RANKS, default 8).
"""
from __future__ import annotations

import copy
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
RUNS = (ROOT / "../data/inputs/runs").resolve()
LOG = ROOT / "results" / "run_log.tsv"

THREAD_ENV = {
    "MALLOC_ARENA_MAX": "2",
    "OMP_NUM_THREADS": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "NUMBA_NUM_THREADS": "1",
}

# Keys the v2 engine core honours on top of v1's (tower-formula base, rule sets A0-A5,
# unphased start, handover/join, sea faces). Rows whose keys stay inside SUPPORTED_V2
# but not SUPPORTED_V1 run on batch_engine_a.py.

# Keys the current (v1) engine honours. Rows whose overrides stay inside this set are
# runnable now; anything else waits for engine A v2 / engine B (docs/engine-a-version-2-plan.md).
SUPPORTED_V1 = {
    "time.phase_frac", "time.hours_per_day", "time.season_days",
    "work_party.residents_by_towers", "work_party.adult_share",
    "work_party.population_ceiling",
    "stone.block_median_kg", "stone.block_sigma", "stone.block_min_kg",
    "stone.block_max_kg", "stone.tonnes_per_tower", "stone.stone_rule",
    "stone.density_kg_m3.basalt", "stone.density_kg_m3.granite",
    "stone.density_kg_m3.limestone/marble", "stone.density_kg_m3.metamorphic",
    "stone.hardness.basalt", "stone.hardness.granite",
    "stone.hardness.limestone/marble", "stone.hardness.metamorphic",
    "stages.geometry.base_diam_m", "stages.geometry.top_diam_m",
    "stages.geometry.tower_height_m", "stages.geometry.course_height_m",
    "stages.facade.cyclopean_ph_m3_mid", "stages.facade.facade_ph_m3_mid",
    "stages.lever_ph_per_block_course", "stages.split_cost_mh",
    "stages.webster_day_fix",
    "transport.drag_speed_ms", "transport.return_walk_ms", "transport.load_unload_h",
    "transport.min_haul_flatm", "transport.pull_kg_per_person", "transport.f_person_kgf",
    "sea.sea_kn", "sea.crew", "sea.transfer_h", "sea.boat_pull_kg_per_person",
    "cooperation.beta3", "cooperation.join_hands_per_block",
}

SUPPORTED_V2 = SUPPORTED_V1 | {
    "stages.tech_rules", "work_party.builders_rule", "work_party.builders_fixed",
    "cooperation.help_mode", "cooperation.tracks", "cooperation.track_cost_mh_per_m",
    "cooperation.shared_quarry", "cooperation.defector_frac", "cooperation.accept_fixed",
    "cooperation.b", "cooperation.setup_mh", "cooperation.imitation",
    "cooperation.fixed_quarry_face", "cooperation.R_m", "cooperation.beta0",
    "cooperation.beta1", "cooperation.beta2", "cooperation.specialisation",
    "cooperation.trust", "cooperation.requests", "time.start_rate",
    "time.start_rate_used", "time.max_seasons", "stages.lift_override",
    "work_party.residents_by_towers", "networks.on", "networks.all",
    "networks.all.groups", "networks.all.shape", "networks.all.partners",
    "networks.all.region", "networks.all.seed_from", "networks.stone.groups",
    "networks.stone.shape", "networks.move.groups", "networks.move.shape",
    "networks.build.groups", "networks.build.shape", "networks.reach",
    "networks.tie_loss_refusals", "networks.p_tie",
    "sites", "ramp.earth_density_kg_m3", "switch.lift_ramp",
    "switch.lift_graded", "switch.lift_graded.lift_ref_kg",
    "switch.vault_dress", "switch.mortar", "switch.found",
    "switch.stage_rates",
    "switch.phase_order", "switch.type_cost",
    "switch.haul_profile",
    "switch.food_cap", "switch.feast_attract",
    "switch.maintenance", "switch.demog",
    "switch.mudbrick", "switch.size_draw",
    "switch.fill",
    "switch.carts", "switch.clearance", "switch.bichrome", "switch.carry",
    "switch.extra_units", "switch.rifascio", "switch.masons",
    "switch.masons.regions",
    "switch.levy",
    "switch.lintel",
    "stages.lift_override",
}


def load_list() -> pd.DataFrame:
    df = pd.read_csv(RUNS / "RUN_LIST.tsv", sep="\t", dtype=str).fillna("")
    return df


def _split_top(s: str) -> list[str]:
    """Split on top-level commas (bracket/brace depth aware)."""
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return parts


def parse_scalar(v: str):
    """Run-list value typing: {k:v,k:v} dicts and [a,b] lists (no spaces, YAML-hostile)
    get a dedicated parser; plain scalars go through yaml."""
    v = v.strip()
    if v == "none":
        return None
    if v.startswith("{") and v.endswith("}"):
        out = {}
        for part in _split_top(v[1:-1]):
            k, _, val = part.partition(":")
            out[k.strip()] = parse_scalar(val)
        return out
    if v.startswith("[") and v.endswith("]"):
        return [parse_scalar(x) for x in _split_top(v[1:-1])]
    return yaml.safe_load(v)


def apply_overrides(params: dict, ov: str) -> tuple[dict, set[str]]:
    """Apply `sec.key=value; ...` overrides onto a deep copy of params.
    Returns (resolved_params, set_of_changed_dotted_keys)."""
    out = copy.deepcopy(params)
    changed: set[str] = set()
    for part in ov.split(";"):
        part = part.strip()
        if not part or part == "(none)":
            continue
        key, _, value = part.partition("=")
        key = key.strip()
        node = out
        pieces = key.split(".")
        for piece in pieces[:-1]:
            node = node.setdefault(piece, {})
        val = parse_scalar(value)
        # dict assignments MERGE into the existing node (leaf-level last wins):
        # R285 sets lift_graded.lift_ref_kg=2500 before lift_graded={mode:rate} and
        # intends both to hold; a replace would silently drop the leaf
        if isinstance(val, dict) and isinstance(node.get(pieces[-1]), dict):
            node[pieces[-1]] = {**node[pieces[-1]], **val}
        else:
            node[pieces[-1]] = val
        changed.add(key)
    return out, changed


def parse_row(ov: str) -> list[tuple[str, str]]:
    """Return [(cell_name, override_string)] for a row's overrides cell."""
    if "||" not in ov:
        return [("single", ov)]
    cells = []
    common = ""
    for chunk in ov.split("||"):
        chunk = chunk.strip()
        m = re.match(r"([A-Za-z0-9_.]+)\{(.*)\}$", chunk, flags=re.S)
        if m and m.group(1) not in ("COMMON",):
            cells.append((m.group(1), m.group(2)))
        elif chunk.startswith("COMMON{"):
            common = chunk[len("COMMON{"):-1]
        else:
            cells.append(("single", chunk))
    return [(name, (common + "; " + own).strip("; ") if common else own)
            for name, own in cells]


def row_keys(ov: str) -> set[str]:
    ks = set()
    for _, cell_ov in parse_row(ov):
        for part in cell_ov.split(";"):
            part = part.strip()
            if part and part != "(none)":
                ks.add(part.split("=")[0].strip())
    return ks


# Keys whose VALUES force the v2 engine even when the key itself is shared with v1
V2_FORCED = {
    "stages.tech_rules", "work_party.builders_rule", "work_party.builders_fixed",
    "cooperation.help_mode", "cooperation.tracks", "cooperation.shared_quarry",
    "cooperation.defector_frac", "cooperation.accept_fixed", "cooperation.b",
    "cooperation.setup_mh", "cooperation.imitation", "cooperation.fixed_quarry_face",
    "time.start_rate", "time.start_rate_used", "time.max_seasons",
    "networks.on", "networks.all", "networks.all.groups", "networks.all.shape",
    "networks.all.partners", "networks.all.region", "networks.all.seed_from",
    "networks.stone.groups", "networks.stone.shape", "networks.move.groups",
    "networks.move.shape", "networks.build.groups", "networks.build.shape",
    "networks.reach", "networks.tie_loss_refusals", "networks.p_tie",
    "sites", "ramp.earth_density_kg_m3", "switch.lift_ramp",
    "switch.lift_graded", "switch.lift_graded.lift_ref_kg",
    "switch.vault_dress", "switch.mortar", "switch.found",
    "switch.stage_rates",
    "switch.phase_order", "switch.type_cost",
    "switch.haul_profile",
    "switch.food_cap", "switch.feast_attract",
    "switch.maintenance", "switch.demog",
    "switch.mudbrick", "switch.size_draw",
    "switch.fill",
    "switch.carts", "switch.clearance", "switch.bichrome", "switch.carry",
    "switch.extra_units", "switch.rifascio", "switch.masons",
    "switch.masons.regions",
    "switch.levy",
    "switch.lintel",
}


SUPPORTED_B = SUPPORTED_V1 | {
    # shared inputs engine B reads (SCENARIOS 19): block stats, day length,
    # phases, sea; plus every daybased key of the run list (census 05 Nov)
    "stone.block_median_kg", "stone.block_sigma", "stone.block_min_kg",
    "stone.block_max_kg", "stone.tonnes_per_tower", "stone.stone_rule",
    "time.hours_per_day", "time.phase_frac", "time.season_days",
    "sea.sea_kn", "sea.crew", "sea.payload_kg", "sea.transfer_h",
    "stages.split_cost_mh", "stages.learning_rate",
    "stages.webster_day_hours", "stages.webster_md_per_tower_quarry",
    "stages.webster_md_per_tower_dress", "stages.webster_md_per_tower_build",
    "stages.quarry_ph_m3_scree", "stages.quarry_ph_m3_joints_low",
    "stages.quarry_ph_m3_joints_high", "stages.facade.cyclopean_ph_m3_mid",
    "stages.facade.facade_ph_m3_mid",
    "daybased.p_coop", "daybased.site_coop_prob", "daybased.household_size",
    "daybased.inter_site_help", "daybased.lit.classes", "daybased.lit.density",
    "daybased.lit.dress", "daybased.lit.haul", "daybased.lit.learning",
    "daybased.lit.lift", "daybased.lit.mu", "daybased.lit.onsite",
    "daybased.lit.oxen", "daybased.lit.quarry", "daybased.lit_rules",
    "engine",   # engine=daybased selects B (only value the list carries)
    "ramp.earth_density_kg_m3", "sites",
}


def row_supported(row) -> tuple[bool, str, str]:
    """(runnable, engine, reason)."""
    if row["family"] == "preparation":
        # provided sea tables are read, not built; the haul-table prep rows are
        # delivered and gate-checked (R306). Nothing here is a model run.
        return True, "prep", "provided preparation row"
    ks = row_keys(row["overrides"])
    if "switch.haul_profile" in ks and "wet:" in row["overrides"]:
        # 16.1 wet profiles: inputs ARE present and hash-verified (extra/*.tif,
        # site_wetground.csv, rivers shp; SHA256SUMS.txt) but the wet rule itself is
        # not implemented yet: refuse loudly rather than silently run the headline
        # (R040/R161/R238/R239)
        return False, "", "needs the wet rule implemented (inputs present and " \
            "hash-verified)"
    m = re.search(r"engine=([A-Za-z0-9_.]+)", row["overrides"])
    if (m and m.group(1) == "daybased") or any(k.startswith("daybased.") for k in ks):
        # engine=daybased rows (all 87 carry it, R057 by value alone): engine B
        unsupported_b = ks - SUPPORTED_B
        if unsupported_b:
            return False, "", "needs engine B more: " + ", ".join(
                sorted(unsupported_b)[:4])
        return True, "b", ""
    if "engine" in ks:
        return False, "", "needs a dedicated engine"
    unsupported_v2 = ks - SUPPORTED_V2
    if unsupported_v2:
        return False, "", "needs engine A v2 more: " + ", ".join(sorted(unsupported_v2)[:4])
    # F2 (OP064): v1 is retired for the list; every row runs on v2
    return True, "v2", ""


def mark_done(run_id: str, wall: float, processes: int, folder: str, note: str = "") -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{run_id}\t{time.strftime('%Y-%m-%d %H:%M:%S')}\t{wall:.0f}\t{processes}\t{folder}\t{note}\n"
    with open(LOG, "a") as f:
        f.write(line)


def done_ids() -> set[str]:
    """Rows with a completed run (FAILED rows are retryable by the queue)."""
    if not LOG.is_file():
        return set()
    out = set()
    for line in LOG.read_text().splitlines():
        if not line or line.startswith("run_id"):
            continue
        parts = line.split("\t")
        if parts and not parts[-1].startswith(("NOT DONE", "FAILED")) and \
                "FAILED" not in line:
            out.add(parts[0])
    return out


def run_cell(cell_name: str, params: dict, changed: set[str], sea_table: str,
             stones7: bool, out_dir: Path, n_ranks: int,
             seed_limit: int | None = None, engine: str = "v1") -> dict:
    """Execute one cell (100 seeds) via the seed-parallel batch runner."""
    from model import params as P

    P.finalize(params, changed)
    out_dir.mkdir(parents=True, exist_ok=True)
    # sweep stale per-seed outputs: an aggregation that globs leftover fragments from
    # earlier attempts mixes runs (the 23:48 "cf83 reproduction" was exactly that)
    for pattern in ("frag_seed*.json", "per_site*seed*.csv", "per_site_*.csv",
                    "done_season_seed*.npy", "done_seed*.npy",
                    "done_season.npy", "summary.json",
                    "master_table.csv", "per_site_mh.csv", "README.txt"):
        for f in out_dir.glob(pattern):
            f.unlink()
    cell_params = out_dir / "parameters_resolved.yaml"
    with open(cell_params, "w") as f:
        yaml.safe_dump(params, f, sort_keys=False)
    env = os.environ.copy()
    env.update(THREAD_ENV)
    if seed_limit:
        env["NURAGHE_SEED_LIMIT"] = str(seed_limit)
    env["NURAGHE_PARAMS"] = str(cell_params)
    env["NURAGHE_SEA_TABLE"] = sea_table or ""
    env["NURAGHE_OUT_DIR"] = str(out_dir)
    if stones7:
        env["NURAGHE_STONES7"] = "1"
    else:
        env.pop("NURAGHE_STONES7", None)
    sites = params.get("sites")
    if sites:
        env["NURAGHE_SITES"] = ",".join(sites) if isinstance(sites, list) else str(sites)
    else:
        env.pop("NURAGHE_SITES", None)
    t0 = time.time()
    runner = {"v1": "src/model/batch_runner.py",
              "v2": "src/model/batch_engine_a.py",
              "b": "src/model/batch_engine_b.py"}[engine]
    proc = subprocess.run(
        ["mpirun", "--allow-run-as-root", "-np", str(n_ranks),
         str(ROOT / ".venv/bin/python"), str(ROOT / runner)],
        cwd=ROOT, env=env, capture_output=True, text=True)
    wall = time.time() - t0
    ok = proc.returncode == 0
    (out_dir / "cell_log.txt").write_text(proc.stdout[-8000:] + "\n--- stderr ---\n" + proc.stderr[-8000:])
    return {"wall": wall, "processes": n_ranks, "folder": str(out_dir),
            "ok": ok, "log_tail": proc.stdout[-1500:] + proc.stderr[-1500:]}


def run_row(row, n_ranks: int | None = None, seed_limit: int | None = None,
            engine: str = "v1") -> None:
    """Run every cell of a row; log per row with wall time, processes, folder."""
    from model import params as P

    rid = row["run_id"]
    if engine == "prep":
        mark_done(rid, 0, 0, row["sea_tables"] or "-", note="provided, read not built")
        print(f"[{rid}] prep/provided -> logged, no model run", flush=True)
        return
    n_ranks = n_ranks or int(os.environ.get("NURAGHE_RANKS", 8))
    # measured 00:36: v1 at 10 ranks pegs the 8 GB cap; 8 ranks = ~6.8 GB
    if engine == "v2":
        # measured 01:24-03:30 (OOM-5..10): 8 ranks always breaches, 7 ranks is
        # wave-variance-marginal (passed R006/R015 three times, OOMed four), and 6
        # ranks OOMed once on the heaviest cell alone (R016 pre_networks, OOM-10).
        # The shed-retry below is the real mechanism: start at the default, shed on
        # signal 9 down to 3. 6 keeps reruns rare outside R016.
        n_ranks = min(n_ranks, int(os.environ.get("NURAGHE_RANKS_V2", 6)))
    if engine == "b":
        # engine B holds per-site piece lists; 7 ranks until measured beside a batch
        n_ranks = min(n_ranks, int(os.environ.get("NURAGHE_RANKS_B", 7)))
    addendum_note = ""
    sea = row["sea_tables"].strip()
    if sea:  # sea_tables paths are relative to the shared glm root
        sea_p = Path(sea)
        sea = str(sea_p if sea_p.is_absolute() else (ROOT.parent / sea_p).resolve())
        # Spec addendum 2 (5 Nov) + the 5 Nov checkpoint order: the clean set
        # reads the 15-floor sea tables from sea_sets_v15b (replaces v15; only
        # NID9220200 on_outcrop False -> True). The released list names
        # data/inputs/sea_sets/<set>/...; redirect when the v15b twin exists.
        if f"{os.sep}sea_sets{os.sep}" in sea:
            v15b = sea.replace(f"{os.sep}sea_sets{os.sep}",
                               f"{os.sep}sea_sets_v15b{os.sep}")
            if os.path.isfile(v15b):
                sea = v15b
                addendum_note = " sea=sea_sets_v15b"
            else:
                v15 = sea.replace(f"{os.sep}sea_sets{os.sep}",
                                  f"{os.sep}sea_sets_v15{os.sep}")
                if os.path.isfile(v15):
                    sea = v15
                    addendum_note = " sea=sea_sets_v15"
    stones7 = "stone.stone_rule=stones7" in row["overrides"]
    cells = parse_row(row["overrides"])
    t0 = time.time()
    ok_all = True
    folders = []
    procs = []
    succ_wall = 0.0            # N5: the successful attempts only
    failed_notes = []          # N5: killed attempts, logged separately
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                capture_output=True, text=True).stdout.strip()
    except Exception:
        commit = "?"
    for cell_name, cell_ov in cells:
        params, changed = apply_overrides(P.load(), cell_ov)
        if engine == "b":
            # E3 (addendum 6): day-based rows are unphased and land-only
            # unless the row itself sets phasing or a sea option
            ks_row = row_keys(row["overrides"])
            if "time.phase_frac" not in ks_row:
                params["time"]["phase_frac"] = None
                changed.add("time.phase_frac")
            if not any(k.startswith("sea.") for k in ks_row) \
                    and not (row.get("sea_tables") or "").strip():
                params["sea"]["sea_kn"] = None
                changed.add("sea.sea_kn")
        base = ROOT / "results" / rid
        out_dir = base / cell_name if len(cells) > 1 else base
        res = run_cell(cell_name, params, changed, sea, stones7, out_dir, n_ranks,
                           seed_limit, engine)
        # OOM shed-retry: a signal-9 kill means this cell's seed wave spiked past the
        # cap; rerun the same cell immediately at one rank fewer (sweep cleared it)
        while (not res["ok"] and "signal 9" in res.get("log_tail", "")
               and (res.get("processes") or n_ranks) > 3):
            shed = (res.get("processes") or n_ranks) - 1
            print(f"[{rid}/{cell_name}] OOM kill: retrying at {shed} ranks", flush=True)
            failed_notes.append(f"{cell_name}@{res.get('processes')}r {res['wall']:.0f}s OOM")
            res = run_cell(cell_name, params, changed, sea, stones7, out_dir, shed,
                           seed_limit, engine)
        succ_wall += res["wall"]   # N5: the attempt that produced the outputs
        ok_all &= res["ok"]
        folders.append(res["folder"])
        procs.append(res.get("processes") or n_ranks)
        if res["ok"] and engine == "v1":
            agg = subprocess.run(
                [str(ROOT / ".venv/bin/python"), str(ROOT / "src/aggregate.py")],
                cwd=ROOT, env={**os.environ, "NURAGHE_AGG_DIR": str(out_dir)},
                capture_output=True, text=True)
            if agg.returncode != 0:
                print(f"[{rid}/{cell_name}] aggregate failed: {agg.stderr[-300:]}",
                      flush=True)
        print(f"[{rid}/{cell_name}] wall {res['wall']:.0f}s ok={res['ok']} -> {res['folder']}",
              flush=True)
        if not res["ok"]:
            print(res["log_tail"][-1200:], flush=True)
    wall = time.time() - t0
    note = (f"{len(cells)} cell(s) engine=v2:{commit} "
            f"py={platform.python_version()} numpy={np.__version__} "
            f"nearface=face0-skipdraw{addendum_note}")
    if failed_notes:
        note += " failed attempts: " + "; ".join(failed_notes)
    if not ok_all:
        note += " FAILED"
    # processes = what actually produced the outputs (shed-retry can lower it)
    rep = max(procs) if procs else n_ranks
    mark_done(rid, succ_wall, rep, ";".join(folders), note)
    print(f"[{rid}] DONE wall {succ_wall:.0f}s (row total {wall:.0f}s incl. retries) "
          f"proc {rep} -> {folders}", flush=True)


def numeric_key(rid: str):
    m = re.search(r"(\d+)", rid)
    return int(m.group(1)) if m else 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    df = load_list()
    if cmd == "list":
        print(df.groupby("family").size().sort_values(ascending=False).to_string())
        print("rows:", len(df))
        return
    if cmd == "plan":
        run_n = cell_n = 0
        for _, row in df.iterrows():
            ok, _eng, why = row_supported(row)
            if ok:
                run_n += 1
                cell_n += len(parse_row(row["overrides"]))
            else:
                print(f"  {row['run_id']} {row['family']}: {why}")
        print(f"runnable now: {run_n} rows / {cell_n} cells; rest needs v2/B (listed above)")
        return
    if cmd == "run":
        targets = set(sys.argv[2].split(","))
        for _, row in df[df["run_id"].isin(targets)].iterrows():
            ok, eng, why = row_supported(row)
            if not ok:
                print(f"[{row['run_id']}] SKIP (not supported yet): {why}", flush=True)
                mark_done(row["run_id"], 0, 0, "", note=f"NOT DONE: {why}")
                continue
            run_row(row, engine=eng)
        return
    if cmd == "queue":
        done = done_ids()
        for _, row in df.iterrows():
            if row["run_id"] in done:
                continue
            ok, eng, why = row_supported(row)
            if not ok:
                continue
            print(f"=== queue -> {row['run_id']} ({row['family']}) [{eng}] ===", flush=True)
            run_row(row, engine=eng)
        print("queue: nothing more runnable", flush=True)
        return
    print(__doc__)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    main()
