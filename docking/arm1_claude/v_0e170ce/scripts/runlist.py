"""Run-list driver, waves 1-3 (DECISION_LOG D041, D044, D049; docs/MODEL_CHOICES.md C31-C38, C40-C52, C53+).

Reads data/inputs/runs/RUN_LIST.tsv (455 rows; SCENARIOS.md section 1 syntax, incl. multi-cell
`COMMON{...} || cell{...}` rows), resolves every row/cell into a scenario of the headline parameter file,
and either runs it (seeds 1-100, seed-parallel, D039) or refuses it with the missing mechanism and its
SCENARIOS.md section.

  .venv/bin/python scripts/runlist.py list [--family F] [--class ready|refused|blocked|prep]
  .venv/bin/python scripts/runlist.py check R099
  .venv/bin/python scripts/runlist.py run R099 [--cells c1 c2] [--procs N] [--force] [--timeout-h H]
  .venv/bin/python scripts/runlist.py run R003 --smoke 30 --seeds 1 2      # <=50-site smoke test only
  .venv/bin/python scripts/runlist.py prep R306                             # stones7 tables (section 21)
  .venv/bin/python scripts/runlist.py prep R081                             # face-table variant(s) of a row
  .venv/bin/python scripts/runlist.py status                                # writes results/runs/RUN_STATUS.tsv
  .venv/bin/python scripts/runlist.py counts                                # parse / support / refusal counts

Outputs per cell: scenarios/runs/<run_id>[__<cell>].yaml, results/runs/<run_id>[/<cell>]/ (seed_*/ with
sites.csv, helpers.csv, trust.csv, island.json, face_use.csv, sites_s22.csv, island_s22.json; summary.json,
summary_island.csv, aggregate_sites.csv/.gpkg, summary_s22.csv/.json, aggregate_s22_sites.csv,
parallel_run.json, worker logs, runlist.log, run_record.json).
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from model import inputs as minputs  # noqa: E402
from model import params as mparams  # noqa: E402

RUN_LIST = ROOT / "data/inputs/runs/RUN_LIST.tsv"
PARAMS = ROOT / "data/inputs/params/parameters_headline.yaml"
CONFIG = ROOT / "config.yaml"
SCEN_DIR = ROOT / "scenarios/runs"
RES_DIR = ROOT / "results/clean_L2L3"  # D065: clean list with ADD-4 L2+L3 ON (results/clean = flags-off record, results/runs = debug)
SMOKE_DIR = ROOT / "results/clean_L2L3_smoke"  # D065
STATUS_TSV = RES_DIR / "RUN_STATUS.tsv"
FACE_VAR_DIR = ROOT / "data/processed/add2/face_variants"  # OP085 ADD-2 (built on demand at min haul 15)
STONES7_DIR = ROOT / "data/processed/add2/stones7"  # OP085 ADD-2 tables (min haul 15); release_* keep data/processed/
STONES7_APPROVAL = STONES7_DIR / "APPROVED"  # created when the lead has checked the R306 tables (D040)
MEM_BUDGET_MB = 15400  # D075 (the lead, VR25): 20 GiB cap, keep measured peak < ~17 GiB: 14 x 1.1 GB (was 8600, D067)
MAX_PROCS = 14  # D075 (the lead, VR25): 32 threads shared, other arm uses 15 ranks: at most 14 (was 6, D071)
PREP_WORKERS = 4  # prep_faces.py workers for derived-table builds (memory: ~4-5 GB peak)
STATUS_COLS = ["run_id", "cell", "family", "scenario", "status", "reason", "wall_s", "procs", "peak_rss_mb_sum",
               "out_dir", "run_signature", "finished_at"]


# =========================================================================== value syntax (section 1)
class SpecError(ValueError):
    pass


_NUM_INT = re.compile(r"[+-]?\d+")
_NUM_FLOAT = re.compile(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?")


def scalar(tok):
    t = tok.strip()
    if t == "":
        raise SpecError("empty value")
    lo = t.lower()
    if lo in ("none", "null"):
        return None
    if lo == "true":
        return True
    if lo == "false":
        return False
    if _NUM_INT.fullmatch(t):
        return int(t)
    if _NUM_FLOAT.fullmatch(t):
        return float(t)
    return t


def _skip_ws(s, i):
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _value(s, i, stops):
    i = _skip_ws(s, i)
    if i < len(s) and s[i] == "[":
        out = []
        i = _skip_ws(s, i + 1)
        if i < len(s) and s[i] == "]":
            return out, i + 1
        while True:
            v, i = _value(s, i, ",]")
            out.append(v)
            i = _skip_ws(s, i)
            if i >= len(s):
                raise SpecError(f"unclosed list in {s!r}")
            if s[i] == ",":
                i += 1
                continue
            if s[i] == "]":
                return out, i + 1
            raise SpecError(f"bad list in {s!r} at {i}")
    if i < len(s) and s[i] == "{":
        out = {}
        i = _skip_ws(s, i + 1)
        if i < len(s) and s[i] == "}":
            return out, i + 1
        while True:
            j = s.find(":", i)
            if j < 0:
                raise SpecError(f"dict entry without ':' in {s!r}")
            key = s[i:j].strip()
            if not key or any(c in key for c in "{}[],"):
                raise SpecError(f"bad dict key {key!r} in {s!r}")
            v, i = _value(s, j + 1, ",}")
            if key in out:
                raise SpecError(f"duplicate dict key {key!r} in {s!r}")
            out[key] = v
            i = _skip_ws(s, i)
            if i >= len(s):
                raise SpecError(f"unclosed dict in {s!r}")
            if s[i] == ",":
                i = _skip_ws(s, i + 1)
                continue
            if s[i] == "}":
                return out, i + 1
            raise SpecError(f"bad dict in {s!r} at {i}")
    j = i
    depth = 0
    while j < len(s):
        c = s[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and c in stops:
            break
        j += 1
    return scalar(s[i:j]), j


def parse_value(text):
    """Value of SCENARIOS.md section 1: [a,b] lists, {k:v} dicts, none/true/false, numbers, bare strings."""
    v, i = _value(text, 0, "")
    if _skip_ws(text, i) != len(text):
        raise SpecError(f"trailing text in value {text!r}")
    return v


def split_top(s, sep):
    out, depth, cur, i = [], 0, [], 0
    while i < len(s):
        c = s[i]
        if c in "[{(":
            depth += 1
        elif c in "]})":
            depth -= 1
            if depth < 0:
                raise SpecError(f"unbalanced brackets in {s!r}")
        if depth == 0 and s.startswith(sep, i):
            out.append("".join(cur))
            cur = []
            i += len(sep)
            continue
        cur.append(c)
        i += 1
    if depth != 0:
        raise SpecError(f"unbalanced brackets in {s!r}")
    out.append("".join(cur))
    return out


def parse_pairs(body):
    pairs = []
    for part in split_top(body, ";"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise SpecError(f"override without '=': {part!r}")
        k, v = part.split("=", 1)
        k = k.strip()
        if not re.fullmatch(r"[A-Za-z_][\w./ -]*", k):
            raise SpecError(f"bad key {k!r}")
        pairs.append((k, parse_value(v.strip())))
    return pairs


def parse_overrides(text):
    """-> [(cell name or '', [(key, value), ...])]; a cell's list is COMMON followed by its own pairs."""
    t = (text or "").strip()
    if t in ("", "(none)"):
        return [("", [])]
    segs = split_top(t, "||")
    if len(segs) == 1:
        return [("", parse_pairs(t))]
    blocks = []
    for seg in segs:
        m = re.fullmatch(r"\s*([^{}\s]+)\s*\{(.*)\}\s*", seg, re.S)
        if not m:
            raise SpecError(f"bad multi-cell segment {seg[:60]!r}")
        blocks.append((m.group(1), parse_pairs(m.group(2))))
    if blocks[0][0] != "COMMON":
        raise SpecError("multi-cell row must start with COMMON{...}")
    common = blocks[0][1]
    cells = [(name, common + own) for name, own in blocks[1:]]
    names = [c for c, _ in cells]
    if len(set(names)) != len(names):
        raise SpecError("duplicate cell names")
    return cells


def read_rows(path=RUN_LIST):
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    for r in rows:
        r["cells"] = parse_overrides(r["overrides"])
    return rows


# =========================================================================== key classification
SW = {  # switch name -> (mechanism, SCENARIOS.md section)
    "demog": ("demographic growth", "9"),
    "phase_order": ("build order", "10"), "type_cost": ("type cost (build order)", "10.2"),
    "food_cap": ("food-limited crews", "11.1"), "feast_attract": ("feast attraction", "11.2"),
    "extra_units": ("extra masonry units", "12"), "rifascio": ("rifascio masonry", "12"),
    "maintenance": ("collapse and repair", "13"),
    "vault_dress": ("vault dressing", "14.1"), "lift_graded": ("mass-graded lift", "14.2"),
    "lift_ramp": ("earth ramps", "14.3"), "found": ("foundations", "14.5"), "mortar": ("mud mortar", "14.6"),
    "fill": ("rubble fill", "14.7"), "clearance": ("field clearance", "14.8"), "mudbrick": ("mudbrick tops", "14.9"),
    "lintel": ("lintels", "14.10"), "bichrome": ("bichrome facing", "14.11"), "carts": ("ox carts", "14.12"),
    "size_draw": ("single-tower size draw", "14.13"), "levy": ("levy", "15.1"), "masons": ("master masons", "15.2"),
    "haul_profile": ("haul profiles", "16.1"), "carry": ("short haul per tonne", "16.2"),
    "stage_rates": ("stage rates", "16.3"),
}
DOC_KEYS = {  # descriptive / derived entries of the parameter file: not parameters of the model
    "time.n_phases", "time.phase_cohort_rule", "work_party.builders_formula", "stone.block_draw_rule",
    "stone.materiale_citation", "transport.trip_h_formula", "transport.drag_cost_formula",
    "transport.kbest_route_note", "sea.sea_trip_formula", "sea.sea_face_crews",
}
SEA_BUILDER_KEYS = {  # read only by the sea-table builder: their effect comes through the row's provided tables
    "sea.sea_grid_factor", "sea.sea_band_m", "sea.coast_band_m", "sea.land_band_m", "sea.beach_max_z_m",
    "sea.beach_max_slope_deg", "sea.hoist_max_z_m", "sea.attach_radius_blocks", "sea.people_walk_to_landing_m",
    "sea.people_embark_h", "sea.people_max_h", "transport.pull_kg_per_person",
}
FACE_AUTO = {"transport.long_min_haul_m", "transport.k_quarries", "transport.kbest_max_settle",
             "cooperation.relay_fractions"}  # face-table keys a variant build can handle (C39-faces)
# drag_speed_ms / return_walk_ms / min_haul_flatm are no longer face-table keys: the face set is the k cheapest
# by mu-0.3 cost and does not depend on speed (D045, C39-faces; the C34 per-speed rebuild is withdrawn).
STONE_SET_KEYS = {"stone.allowed_stones", "stone.nodata_snap_radius_cells", "stone.rasterize_all_touched",
                  "stone.unreachable_policy", "stone.materiale_map"}
MU_KEYS = {"transport.mu_short", "transport.mu_long", "transport.baseline_mu"}

_P0 = None


def p0():
    global _P0
    if _P0 is None:
        _P0 = mparams.apply_overrides(mparams.load_yaml(PARAMS), {})  # with the spec addenda (OP085 ADD-1, ADD-2)
    return _P0


def _in_params(key):
    cur = p0()
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True


def _get(p, key):
    cur = p
    for part in key.split("."):
        cur = cur[part]
    return cur


def fmt_kn(v):
    return f"{float(v):g}"


_CFG = None


def _cfg():
    global _CFG
    if _CFG is None:
        _CFG = minputs.load_config(CONFIG)
    return _CFG


def analyse(row, cell, pairs):
    """Resolve one cell. Returns a dict: overrides (param keys), extras (sites), p (resolved params or None),
    missing [(mechanism, section)], needs [derived-table needs], notes, klass (ready|refused|blocked|prep)."""
    a = {"run_id": row["run_id"], "cell": cell, "family": row["family"], "scenario": cell or row["scenario"],
         "row_scenario": row["scenario"], "overrides": {}, "sites": None, "missing": [], "needs": [], "notes": [],
         "sea_tables": minputs.sea_sets_rel(row["sea_tables"], _cfg()), "p": None, "faces_parquet": None}
    miss = a["missing"]

    def need(mech, sec):
        if (mech, sec) not in miss:
            miss.append((mech, sec))

    if row["family"] == "preparation":
        a["klass"] = "prep"
        return a
    if dict(pairs).get("engine") == "daybased":  # D050: engine B (model_b/RUNLIST_INTEGRATION.md)
        return analyse_b(a, pairs)
    for k, v in pairs:
        top = k.split(".")[0]
        if k == "engine":
            if v == "daybased":
                need("engine B: day-based model", "19")
            else:
                need(f"engine={v}", "undefined")
        elif top == "daybased":
            need("engine B: day-based model", "19")
        elif top == "networks":  # wave 2 (D044): section 7, validated below
            a["overrides"][k] = v
        elif top == "switch":  # wave 3 (D049): sections 9-16, validated on the resolved switch dict below
            name = k.split(".")[1]
            if name not in SW:
                need(f"switch.{name}", "undefined")
            a["overrides"][k] = v
        elif k == "ramp.earth_density_kg_m3":  # wave 3: 14.3
            if not (isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0):
                need(f"ramp.earth_density_kg_m3={v}", "14.3")
            a["overrides"][k] = v
        elif k == "stages.lift_override":  # wave 3: 14.4
            if v not in ("stair", "lever", "ramp"):
                need(f"stages.lift_override={v}", "14.4")
            a["overrides"][k] = v
        elif k == "stages.tech_rules":  # wave 2: tower-formula base (section 3)
            if v not in (None, "none"):
                need(f"stages.tech_rules={v}", "undefined")
            a["overrides"][k] = None
        elif k == "sites":
            a["sites"] = [str(u) for u in (v if isinstance(v, list) else [v])]
        elif k == "work_party.builders_rule":
            if v not in ("tower_formula", "fixed"):
                need(f"work_party.builders_rule={v}", "undefined")
            a["overrides"][k] = v
        elif k == "cooperation.fixed_quarry_face":  # wave 2 (section 4.4)
            if not (isinstance(v, int) and not isinstance(v, bool) and v >= 0):
                need(f"cooperation.fixed_quarry_face={v}", "4.4")
            a["overrides"][k] = v
        elif k in mparams.DEFINED_NEW_KEYS:
            a["overrides"][k] = v
        elif k in DOC_KEYS or top == "derived":
            need(f"{k} is descriptive/derived, not a model parameter", "-")
        elif not _in_params(k):
            need(f"undefined key {k}", "-")
        else:
            a["overrides"][k] = v
    # value-dependent support of headline keys
    ov = a["overrides"]
    # wave 2 (D044): help mode handover (4.2), tracks / shared quarries (4.3), defectors (4.1) are implemented
    if ov.get("cooperation.help_mode", "join") not in ("join", "handover"):
        need(f"cooperation.help_mode={ov['cooperation.help_mode']}", "4.2")
    tbase = "stages.tech_rules" in ov
    if tbase != (ov.get("work_party.builders_rule") == "tower_formula"):
        need("stages.tech_rules=none and builders_rule=tower_formula only together", "3")
    if (ov.get("cooperation.tracks") is True or "cooperation.fixed_quarry_face" in ov) and not tbase:
        need("tracks / fixed face are defined on the tower-formula base only", "4.3/4.4")
    for k, v in ov.items():
        if k.startswith("networks."):
            m = _network_key_problem(k, v)
            if m:
                need(m, "7")
    for k in ov:
        if k in STONE_SET_KEYS:
            need(f"stone-set rebuild for {k}", "derived table")
        if k in MU_KEYS:
            need(f"cost rasters at another mu ({k})", "CHECK.md 3 item 3")
        if k in SEA_BUILDER_KEYS:
            a["notes"].append(f"{k} is read only by the sea-table builder: its effect is in the row's sea tables")
    if a["family"].startswith("daybased"):
        need("engine B: day-based model", "19")
    # resolve the parameters
    if not miss:
        try:
            a["p"] = mparams.apply_overrides(copy.deepcopy(p0()), ov)
        except (KeyError, TypeError) as e:
            need(f"override cannot be applied: {e}", "-")
    p = a["p"]
    if p is not None:
        tm = p["time"]
        swd = p.get("switch") or {}
        if tm["phase_frac"] is None:
            if not tm.get("start_rate_used"):
                if swd.get("demog") is None:
                    need("demographic start (phase_frac none, start_rate_used false) without switch.demog", "9")
            elif tm.get("start_rate") is None:
                need("time.start_rate missing for an unphased start", "5")
            if p["work_party"]["population_ceiling"] is not None:
                need("population ceiling under an unphased start (undefined)", "5/8")
        if p["cooperation"]["R_m"] > p0()["cooperation"]["R_m"]:
            a["notes"].append(f"R_m {p['cooperation']['R_m']:.0f} m beyond the neighbour table: pairs from "
                              "coordinates (C51)")
        for name, val in sorted(swd.items()):  # wave 3 (D049)
            prob = switch_problem(name, val, p)
            if prob:
                need(prob, SW.get(name, ("", "undefined"))[1])
        if swd:
            if mparams.is_tower_base(p):
                need("wave-3 switches on the tower-formula base (undefined)", "3")
            if swd.get("demog") is not None and (tm["phase_frac"] is not None or tm.get("start_rate_used")):
                need("switch.demog needs time.phase_frac=none and start_rate_used=false", "9")
            if swd.get("phase_order") is not None and tm["phase_frac"] is None:
                need("switch.phase_order needs phased cohorts", "10")
            a["notes"].append("wave-3 switches: one process per seed (D039), shared state in the model (C52)")
        if p.get("networks") and p["networks"].get("on") is not True:
            need("networks.* keys without networks.on=true", "7")
        if mparams.is_tower_base(p) and not a.get("blocked"):
            fpath = a["faces_parquet"] or (ROOT / yaml.safe_load(open(CONFIG))["model"]["site_faces_parquet"])
            try:
                from model import towerbase as mtb
                mtb.check_routes(p, fpath)
                a["needs"].append("route moves (scripts/prep_routes.py) for the face table: present")
            except (FileNotFoundError, ValueError) as e:
                a["blocked"] = f"tower-formula base: {e}"
        # sea tables (section 6, sea_sets/README.md)
        st = a["sea_tables"]
        kn = p["sea"]["sea_kn"]
        if kn is None:
            if st:
                need("sea.sea_kn none but the row names sea tables", "6")
        else:
            m = re.fullmatch(r"data/inputs/sea_sets(?:_v15b?)?/([^/]+)/sites_haul_sea([0-9.]+)kn\.csv", st)
            if not st:
                need(f"sea.sea_kn={fmt_kn(kn)} but the row names no sea tables", "6")
            elif not m:
                need(f"unreadable sea_tables entry {st!r}", "1")
            elif abs(float(m.group(2)) - float(kn)) > 1e-9:
                need(f"sea table speed {m.group(2)} kn != sea.sea_kn {fmt_kn(kn)}", "6")
            elif not (ROOT / st).exists():
                need(f"missing sea table {st}", "6")
        # face table (C39-faces)
        fp, fp0 = minputs.face_table_params(p), minputs.face_table_params(p0())
        changed = {k for k in fp if minputs._norm(fp[k]) != minputs._norm(fp0[k])}
        if "stone.stone_rule" in changed:
            if p["stone"]["stone_rule"] != "stones7" or changed - {"stone.stone_rule"}:
                need("face tables for this stone rule / combination", "21")
            else:
                a["faces_parquet"] = STONES7_DIR / "site_faces.parquet"
                a["needs"].append("stones7 tables (prep R306, section 21)")
                if not a["faces_parquet"].exists():
                    a["blocked"] = "needs the R306 stones7 tables: run `scripts/runlist.py prep R306`"
                elif not STONES7_APPROVAL.exists():
                    a["blocked"] = ("R306 tables await the lead's check before R308 (D040); create "
                                    f"{STONES7_APPROVAL.relative_to(ROOT)} when approved")
        elif changed:
            if changed - FACE_AUTO:
                pass  # mu / stone-set keys already refused above
            else:
                tag = face_variant_tag(p)
                a["faces_parquet"] = FACE_VAR_DIR / tag / "site_faces.parquet"
                a["needs"].append(f"face-table variant {tag} ({', '.join(sorted(changed))})"
                                  + ("" if a["faces_parquet"].exists() else "; built automatically by `run`"))
    a["klass"] = "refused" if miss else ("blocked" if a.get("blocked") else "ready")
    return a


_NUM = (int, float)


def _isnum(x, lo=None, hi=None):
    return isinstance(x, _NUM) and not isinstance(x, bool) and (lo is None or x >= lo) and (hi is None or x <= hi)


SWITCH_KEYS = {  # wave 3 (D049): required keys of each switch dict (SCENARIOS.md sections 9-16)
    "demog": {"r", "span_seasons"}, "maintenance": {"p_collapse", "repair_frac", "occupation_years"},
    "vault_dress": {"v"}, "found": {"depth_m"}, "mortar": {"m"}, "fill": {"f"}, "clearance": {"Y_t_ha", "R_m"},
    "mudbrick": {"h_m"}, "lintel": {"kg", "max_asks", "fallback_seasons"}, "bichrome": {"b"},
    "carts": {"min_towers", "payload_t", "men_per_wagon", "loaded_ms", "empty_ms", "load_ph_per_t"},
    "size_draw": {"floor_shares", "volume", "height"}, "levy": {"share", "min_towers", "R_m", "days"},
    "masons": {"pool0", "per_new", "vault_share", "need", "exempt_types"}, "carry": {"ph_per_t", "max_m"},
    "rifascio": {"min_towers", "perimeter_m", "height_m", "thickness_m", "fill", "share"},
    "food_cap": {"catchment_file", "arable_share", "cropped_share", "net_yield_kg_ha", "pasture_kg_ha",
                 "surplus_share", "ration_kg", "min_hands"},
    "feast_attract": {"catchment_file", "arable_share", "cropped_share", "net_yield_kg_ha", "pasture_kg_ha",
                      "surplus_share", "ration_kg", "beta4"},
}
ARABLE = {"I", "II", "III", "IV", "V", "VI", "VII", "VIII", "urban", "water"}


def switch_problem(name, v, p):
    """Validate one resolved switch dict (wave 3); returns a problem text or None."""
    if name not in SW:
        return f"switch.{name} undefined"
    if not isinstance(v, dict):
        return f"switch.{name} is not a dict"
    req = SWITCH_KEYS.get(name)
    if req is not None and not req <= set(v):
        return f"switch.{name} lacks {sorted(req - set(v))}"
    if name in ("food_cap", "feast_attract"):
        if set(v["arable_share"]) != ARABLE:
            return f"switch.{name}.arable_share classes {sorted(v['arable_share'])}"
        fpath = ROOT / "data/inputs/extra" / Path(str(v["catchment_file"])).name
        if not fpath.exists():
            return f"switch.{name}: catchment table {fpath.name} missing"
    if name == "phase_order":
        r = v.get("rule")
        if r == "staged":
            if not _isnum(v.get("staged_share"), 0, 1) or set(v) - {"rule", "staged_share", "addition_crew_factor"}:
                return f"switch.phase_order staged {v}"
        elif r == "types_first":
            if not isinstance(v.get("types"), list):
                return f"switch.phase_order types_first {v}"
        elif r == "emulation":
            if not (_isnum(v.get("strength"), 0) and _isnum(v.get("R_m"), 0)):
                return f"switch.phase_order emulation {v}"
        else:
            return f"switch.phase_order rule {r}"
    if name in ("type_cost",):
        if not all(isinstance(x, dict) and {"volume", "height"} <= set(x) for x in v.values()):
            return f"switch.type_cost {v}"
    if name == "lift_graded" and v.get("mode") not in ("rate", "order"):
        return f"switch.lift_graded mode {v.get('mode')}"
    if name == "lift_ramp":
        need_k = {"kind", "h_m", "slope"} | ({"width_m"} if v.get("kind") == "straight" else {"width0_m", "width1_m"})
        if v.get("kind") not in ("spiral", "straight") or not need_k <= set(v):
            return f"switch.lift_ramp {v}"
    if name == "masons":
        if v.get("need") not in ("tholos", "complex") or v.get("regions") not in (None, "tribes", "regions8"):
            return f"switch.masons need/regions {v.get('need')}/{v.get('regions')}"
    if name == "extra_units":
        if not set(v) <= {"wall", "village"}:
            return f"switch.extra_units parts {sorted(v)}"
        if "wall" in v and not {"min_towers", "perimeter_by_towers", "height_m", "thickness_m", "fill"} <= set(v["wall"]):
            return "switch.extra_units.wall keys"
        if "village" in v and not {"min_towers", "huts_by_towers", "hut_diam_m", "wall_thick_m", "wall_height_m",
                                   "fill"} <= set(v["village"]):
            return "switch.extra_units.village keys"
    if name == "haul_profile":
        if not set(v) <= {"short", "long", "wet", "walk"}:
            return f"switch.haul_profile parts {sorted(v)}"
        for r in ("short", "long"):
            if r in v and (not set(v[r]) <= {"pull_kg", "moves", "speed_ms", "load_ph_per_t"}
                           or v[r].get("moves") not in (None, "c03")):
                return f"switch.haul_profile.{r} {v[r]}"
        if "wet" in v:
            w = v["wet"]
            if w.get("moves") not in ("c0281", "c0228", "c019") or w.get("mode") not in ("all", "route_share"):
                return f"switch.haul_profile.wet {w}"
            if w["mode"] == "route_share" and w.get("key") not in ("wet500", "sandwet500"):
                return f"switch.haul_profile.wet key {w.get('key')}"
        if "walk" in v and not {"kg_per_person", "min_crew", "speed_ms", "load_h", "min_kg"} <= set(v["walk"]):
            return f"switch.haul_profile.walk {v['walk']}"
    if name == "stage_rates":
        if not set(v) <= {"quarry_ph_m3", "build_ph_m3", "facade_dress_ph_m3", "webster_dress_hours"}:
            return f"switch.stage_rates keys {sorted(v)}"
        if "quarry_ph_m3" in v and set(v["quarry_ph_m3"]) != {"joints_low"}:
            return f"switch.stage_rates.quarry_ph_m3 {v['quarry_ph_m3']}"
    return None


def analyse_b(a, pairs):
    """Engine B rows (overrides contain engine=daybased; SCENARIOS.md 19-20): every pair is an override, resolved and
    validated by model_b.params (unknown keys / bad values raise); engine B's own p decides the sea check (B01/B02);
    rows whose literature haul table is not built are blocked."""
    import tempfile
    from model_b import haul as bhaul
    from model_b import params as bparams
    a["engine"] = "b"
    miss = a["missing"]
    a["overrides"] = {k: v for k, v in pairs}
    tmp = None
    if "sites" in a["overrides"]:
        v = a["overrides"]["sites"]
        a["sites"] = [str(u) for u in (v if isinstance(v, list) else [v])]
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
            yaml.safe_dump({"name": cell_name(a), "overrides": dict(a["overrides"])}, fh, sort_keys=False)
            tmp = fh.name
        a["p"], _s = bparams.resolve(PARAMS, tmp)
    except (KeyError, ValueError, TypeError) as e:
        miss.append((f"engine B override cannot be applied: {e}", "19"))
    finally:
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)
    p = a["p"]
    if p is not None:
        st, kn = a["sea_tables"], p["sea"]["sea_kn"]
        if kn is None:
            if st:
                miss.append(("sea.sea_kn none but the row names sea tables", "6"))
        else:
            m = re.fullmatch(r"data/inputs/sea_sets(?:_v15b?)?/([^/]+)/sites_haul_sea([0-9.]+)kn\.csv", st)
            if not st:
                miss.append((f"sea.sea_kn={fmt_kn(kn)} but the row names no sea tables", "6"))
            elif not m:
                miss.append((f"unreadable sea_tables entry {st!r}", "1"))
            elif abs(float(m.group(2)) - float(kn)) > 1e-9:
                miss.append((f"sea table speed {m.group(2)} kn != sea.sea_kn {fmt_kn(kn)}", "6"))
            elif not (ROOT / st).exists():
                miss.append((f"missing sea table {st}", "6"))
        hl = p["daybased"]["lit"]["haul"]
        if hl in bhaul.TABLE_FILES:
            hp = bhaul.ENGB / f"haul_{bhaul.TABLE_FILES[hl]}.csv"
            a["needs"].append(f"engine-B haul table {hp.relative_to(ROOT)}")
            if not hp.exists():
                a["blocked"] = f"{hp.relative_to(ROOT)} missing: run .venv/bin/python -m model_b.prep_haul"
    a["notes"].append("engine B (model_b, SCENARIOS.md 19): run_seeds_parallel.py --engine b, summary model_b.summarise")
    a["klass"] = "refused" if miss else ("blocked" if a.get("blocked") else "ready")
    return a


NET_GROUPS = ("G3_canton", "G5", "G9_verify", "G20_system", "G50", "G133_tribe")
NET_SHAPES = re.compile(r"hub|chain|complete|smallworld|kmesh[1-9]\d*")


def _network_key_problem(k, v):
    """Section 7 keys of the run list; returns a problem text or None."""
    parts = k.split(".")
    if k == "networks.on":
        return None if v is True else f"networks.on={v}"
    if k == "networks.reach":
        return None if v in (1, 2, 3) else f"networks.reach={v}"
    if k == "networks.tie_loss_refusals":
        return None if isinstance(v, int) and v >= 1 else f"networks.tie_loss_refusals={v}"
    if len(parts) == 2 and parts[1] == "all":
        return None if v is None else f"networks.all={v}"
    if len(parts) == 3 and parts[1] in ("all", "stone", "move", "build"):
        key = parts[2]
        if key == "groups":
            return None if v in NET_GROUPS else f"networks groups {v}"
        if key == "shape":
            return None if isinstance(v, str) and NET_SHAPES.fullmatch(v) else f"networks shape {v}"
        if key == "partners":
            return None if isinstance(v, int) and v >= 1 else f"networks partners {v}"
        if key == "region":
            return None if v in ("north", "central", "south", "dense") else f"networks region {v}"
        if key == "seed_from":
            return None if v in ("on_outcrop", "off_outcrop") else f"networks seed_from {v}"
    return f"undefined key {k}"


def face_variant_tag(p):
    fp = minputs.face_table_params(p)
    blob = json.dumps({k: minputs._norm(v) for k, v in fp.items()}, sort_keys=True, default=str)
    return "fv_" + hashlib.sha256(blob.encode()).hexdigest()[:10]


def all_cells(rows=None):
    rows = rows or read_rows()
    out = []
    for r in rows:
        for cell, pairs in r["cells"]:
            out.append(analyse(r, cell, pairs))
    return out


def reason_of(a):
    if a["klass"] == "refused":
        return "; ".join(f"needs mechanism {m} (section {s})" for m, s in a["missing"])
    if a["klass"] == "blocked":
        return a["blocked"]
    return ""


def auto_procs(p):
    """Seed-parallel process count inside the 8 GB cap (C37). Measured peak RSS per process (whole island,
    final code): ~0.77 GB for staged starts (P10/P20: only the active cohort holds its blocks); all 7,167 sites at
    once: ~1.05 GB before OP085, 0.87 GB after the run-time fix (block slices, trimmed copy; candidate lists freed
    after the asks; P100 seed 1, D055), so 900 MB per process at 1,350 t per tower: 8 processes."""
    if "daybased" in p:  # D050 engine B: ~0.4 GB per process, up to ~0.9 GB with inter-site help
        est = 900.0 if p["daybased"].get("inter_site_help") else 400.0
        return max(1, min(MAX_PROCS, int(MEM_BUDGET_MB // est)))
    t = p["time"]
    all_at_once = t["phase_frac"] == 1 or (t["phase_frac"] is None and float(t.get("start_rate") or 0) >= 1)
    scale = float(p["stone"]["tonnes_per_tower"]) / 1350.0
    est = 900.0 * (0.3 + 0.7 * scale) if all_at_once else 850.0 * (1.0 + 0.1 * (scale - 1.0))
    if any(v is not None for v in (p.get("switch") or {}).values()):
        # D069: wave-3 switch rows measured ~1.18 GB per process (R033 levy, OOM on 10 procs): assume >= 1.3 GB
        est = max(est, SWITCH_EST_MB)
    if (p.get("switch") or {}).get("levy") is not None:
        # D072 (the lead, 6 Nov): levy rows peak ~1.75-1.85 GB per process (R149 OOM on 6 procs): assume 2000 MB
        est = max(est, LEVY_EST_MB)
    return max(1, min(MAX_PROCS, int(MEM_BUDGET_MB // est)))


LEVY_EST_MB = 2000.0  # D072 (the lead, 6 Nov): per-process estimate of levy rows
SWITCH_EST_MB = 1300.0  # D069 (the lead): per-process memory estimate of wave-3 switch rows


def cell_name(a):
    return a["run_id"] + (f"__{a['cell']}" if a["cell"] else "")


def out_dir(a, smoke=False):
    base = SMOKE_DIR if smoke else RES_DIR
    return base / a["run_id"] / a["cell"] if a["cell"] else base / a["run_id"]


# =========================================================================== scenario files
def scenario_dict(a, smoke_sites=None):
    s = {"name": cell_name(a) + ("__smoke" if smoke_sites else ""), "run_id": a["run_id"], "cell": a["cell"] or None,
         "family": a["family"], "scenario": a["scenario"],
         "overrides": {k: v for k, v in sorted(a["overrides"].items())},
         "sea_tables": a["sea_tables"] if a["p"]["sea"]["sea_kn"] is not None else ""}
    if a.get("engine") == "b":  # D050: the row's column as is (engine B's own sea rule, B02)
        s["sea_tables"] = a["sea_tables"]
    if a["faces_parquet"] is not None:
        s["faces_parquet"] = str(Path(a["faces_parquet"]).relative_to(ROOT))
    sites = smoke_sites or a["sites"]
    if sites is not None:
        s["sites"] = list(sites)
    return s


def write_scenario(a, smoke_sites=None):
    SCEN_DIR.mkdir(parents=True, exist_ok=True)
    s = scenario_dict(a, smoke_sites)
    path = SCEN_DIR / f"{s['name']}.yaml"
    path.write_text("# written by scripts/runlist.py (D041); overrides of parameters_headline.yaml\n"
                    + yaml.safe_dump(s, sort_keys=False, allow_unicode=True))
    return path, s["name"]


# =========================================================================== derived-table builds
def _abs_config(cfg_overrides, params_path, outdir):
    """A config.yaml copy with absolute paths (prep scripts resolve paths against the config's folder)."""
    cfg = yaml.safe_load(open(CONFIG))
    for sec in ("inputs", "outputs"):
        for k, v in list(cfg[sec].items()):
            if k in ("sites_layer", "lithology_field"):
                continue
            cfg[sec][k] = str(ROOT / v)
    cfg["inputs"]["params_yaml"] = str(params_path)
    cfg["outputs"]["site_faces_parquet"] = str(outdir / "site_faces.parquet")
    cfg["outputs"]["site_faces_stats_json"] = str(outdir / "prep_faces_stats.json")
    for k, v in cfg_overrides.items():
        sec, key = k.split(".", 1)
        cfg[sec][key] = v
    path = outdir / "prep_config.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return path


def build_faces(outdir, p_face, cfg_overrides, log_name, workers=PREP_WORKERS):
    """Run scripts/prep_faces.py with parameters p_face into outdir; writes face_params.json on success."""
    outdir.mkdir(parents=True, exist_ok=True)
    ppath = outdir / "params_resolved.yaml"
    ppath.write_text(yaml.safe_dump(p_face, sort_keys=False, allow_unicode=True))
    cfgp = _abs_config(dict({"parameters.min_haul_flatm": p_face["transport"]["min_haul_flatm"]}, **cfg_overrides),
                       ppath, outdir)
    t0 = time.time()
    with open(outdir / log_name, "w") as log:
        rc = subprocess.call([sys.executable, str(ROOT / "scripts/prep_faces.py"),
                              "--config", str(cfgp), "--workers", str(workers)],
                             cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    if rc != 0:
        raise RuntimeError(f"prep_faces.py failed (exit {rc}); log {outdir / log_name}")
    (outdir / "face_params.json").write_text(json.dumps(minputs.face_table_params(p_face), indent=1,
                                                        sort_keys=True, default=str))
    return time.time() - t0


def build_face_variant(a, workers=PREP_WORKERS):
    """C39-faces: rebuild the face table for a cell that changes a face-table key (rails threshold, k, search cap,
    relay fractions). Only the face-table keys are changed from the headline file, so all rows sharing them share
    a table. Speed / min-haul overrides never get here (they do not change the C03 face set)."""
    p_face = copy.deepcopy(p0())
    for k in minputs.FACE_TABLE_KEYS:
        p_face[k[0]][k[1]] = copy.deepcopy(a["p"][k[0]][k[1]])
    outdir = Path(a["faces_parquet"]).parent
    print(f"building face-table variant {outdir.name} ...", flush=True)
    wall = build_faces(outdir, p_face, {}, "prep_faces.log", workers)
    _compare_faces(outdir)
    print(f"face-table variant {outdir.name} built in {wall:.0f} s", flush=True)
    return wall


def _compare_faces(outdir):
    """Record how far the variant's face sets differ from the headline table (reporting only)."""
    import pandas as pd
    base = pd.read_parquet(minputs.model_paths(minputs.load_config(CONFIG))["site_faces"],
                           columns=["UID", "mode", "face_id", "face_rank"])
    var = pd.read_parquet(outdir / "site_faces.parquet", columns=["UID", "mode", "face_id", "face_rank"])
    b = base[base["mode"] == "land"].sort_values(["UID", "face_rank"]).groupby("UID")["face_id"].apply(tuple)
    v = var[var["mode"] == "land"].sort_values(["UID", "face_rank"]).groupby("UID")["face_id"].apply(tuple)
    j = pd.concat([b.rename("b"), v.rename("v")], axis=1)
    rep = {"n_sites": int(len(j)),
           "same_ordered_land_faces": int((j["b"] == j["v"]).sum()),
           "same_land_face_set": int(sum(set(x) == set(y) for x, y in zip(j["b"], j["v"]))),
           "same_rank0_land_face": int(sum(x[0] == y[0] for x, y in zip(j["b"], j["v"])))}
    (outdir / "compare_with_headline_faces.json").write_text(json.dumps(rep, indent=1))
    return rep


def prep_stones7(workers=PREP_WORKERS):
    """R306 (SCENARIOS.md sections 17, 21): under stone.stone_rule=stones7 every site may quarry any of the
    7 permitted classes. Builds into data/processed/stones7/: the stone sets, the k cheapest faces per site
    by C03 (prep_faces.py, same rule as the headline table, D045) and the per-site haul table at mu 0.3 / 0.38 / 0.1
    (cheapest mu-0.3 face, re-priced on the same moves). R308 is not run here."""
    import pandas as pd
    STONES7_DIR.mkdir(parents=True, exist_ok=True)
    p7 = copy.deepcopy(p0())
    p7["stone"]["stone_rule"] = "stones7"
    seven = sorted(p7["stone"]["allowed_stones"])
    sets = pd.read_csv(ROOT / "data/inputs/stone/site_stone_sets.csv")
    s7 = pd.DataFrame({"UID": sets["UID"], "stone_set": "; ".join(seven), "Q_SRC": "stones7"})
    s7_path = STONES7_DIR / "site_stone_sets_stones7.csv"
    s7.to_csv(s7_path, index=False)
    t0 = time.time()
    wall = build_faces(STONES7_DIR, p7, {"inputs.stone_sets_csv": str(s7_path)}, "prep_faces.log", workers)
    f = pd.read_parquet(STONES7_DIR / "site_faces.parquet")
    land = f[f["mode"] == "land"]
    haul = (land.sort_values(["UID", "face_rank"]).groupby("UID").head(1)
            [["UID", "face_id", "source_class", "on_outcrop", "C03", "C038", "C01", "L_m", "rails", "C_site"]])
    haul.to_csv(STONES7_DIR / "site_haul_by_mu.csv", index=False)
    cmp = _compare_faces(STONES7_DIR)
    from faces_check import check_csv  # D045: supervisor check file, same format as faces_check_v3.csv
    chk_sha, _ = check_csv(STONES7_DIR / "site_faces.parquet", STONES7_DIR / "faces_check_stones7.csv")
    rec = {"run_id": "R306", "built": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "wall_s": round(time.time() - t0, 1), "prep_faces_wall_s": round(wall, 1),
           "n_sites": int(f["UID"].nunique()), "n_face_rows": int(len(f)),
           "land_faces_per_site": {str(k): int(v) for k, v in land.groupby("UID").size().value_counts().sort_index().items()},
           "rank0_land_class_counts": {str(k): int(v) for k, v in land[land.groupby("UID")["face_rank"].transform("min") == land["face_rank"]]["source_class"].value_counts().items()},
           "compare_with_headline_faces": cmp, "faces_check_stones7_sha256": chk_sha,
           "face_rule": "k cheapest distinct faces by C03 (mu 0.3); ties C03, class, face_id (D045)",
           "files": {p.name: mparams.sha256_file(p) for p in sorted(STONES7_DIR.iterdir())
                     if p.suffix in (".parquet", ".csv")},
           "note": "R308 must not run until the lead has checked these tables (create APPROVED in this folder)."}
    (STONES7_DIR / "PREP_RECORD.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec, indent=1))
    return rec


# =========================================================================== running
def _record(a, smoke, **kw):
    d = out_dir(a, smoke)
    d.mkdir(parents=True, exist_ok=True)
    rec = {"run_id": a["run_id"], "cell": a["cell"], "family": a["family"], "scenario": a["scenario"]}
    rec.update(kw)
    (d / "run_record.json").write_text(json.dumps(rec, indent=1, default=str))
    return rec


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def summarise_s22(run):
    """Section 22 summaries: per seed island man-hours and island time; per site mean/min/max."""
    import pandas as pd
    rows = []
    for f in sorted(run.glob("seed_*/island_s22.json")):
        j = json.loads(f.read_text())
        rows.append({k: j[k] for k in ("seed", "island_mh", "island_time", "finished", "max_finish_day",
                                       "max_finish_season", "island_tonnes", "n_sites", "n_finished")})
    df = pd.DataFrame(rows).sort_values("seed")
    df.to_csv(run / "summary_s22.csv", index=False)
    s = {}
    for c in ("island_mh", "island_time", "island_tonnes", "max_finish_day"):
        x = pd.to_numeric(df[c], errors="coerce")
        s[c] = {"mean": float(x.mean()), "sd": float(x.std(ddof=1)) if x.count() > 1 else 0.0,
                "min": float(x.min()), "max": float(x.max()), "n": int(x.count())}
    s["_seeds"] = df["seed"].tolist()
    s["_all_finished"] = bool(df["finished"].all())
    s["island_time_rule"] = json.loads(next(run.glob("seed_*/island_s22.json")).read_text())["island_time_rule"]
    (run / "summary_s22.json").write_text(json.dumps(s, indent=1))
    sites = pd.concat([pd.read_csv(f) for f in sorted(run.glob("seed_*/sites_s22.csv"))], ignore_index=True)
    cols = [c for c in sites.columns if c.startswith("mh_")] + ["builders", "tonnes", "start_season",
                                                                 "finish_season", "start_day", "finish_day"]
    g = sites.groupby("UID", sort=True)
    agg = g[cols].agg(["mean", "min", "max"])
    agg.columns = [f"{c}_{k}" for c, k in agg.columns]
    out = g[["TWR_N"]].first().join(agg).reset_index()
    out.insert(1, "n_seeds", g.size().values)
    out.to_csv(run / "aggregate_s22_sites.csv", index=False)
    return s, df


def run_cell(a, procs, seeds, smoke_n=None, force=False, timeout_h=None):
    smoke = smoke_n is not None
    d = out_dir(a, smoke)
    if procs is None and a["p"] is not None:
        procs = auto_procs(a["p"])
    if a["klass"] != "ready":
        reason = reason_of(a)
        if not smoke:
            _record(a, False, status="not_done", reason=reason, finished_at=_now())
        print(f"{cell_name(a)}: NOT DONE - {reason}")
        return False
    if (d / "run_record.json").exists() and not force:
        old = json.loads((d / "run_record.json").read_text())
        if old.get("status") == "done":
            print(f"{cell_name(a)}: already done ({d}); use --force to rerun")
            return True
    if d.exists() and any(d.glob("seed_*")):
        keep = d.parent / f"{d.name}.superseded_{dt.datetime.now().strftime('%Y%m%dT%H%M%S')}"
        d.rename(keep)
        print(f"previous output moved to {keep}")
    d.mkdir(parents=True, exist_ok=True)
    log = open(d / "runlist.log", "a")

    def say(msg):
        print(msg, flush=True)
        log.write(f"{_now()} {msg}\n")
        log.flush()

    smoke_sites = None
    if smoke:
        import geopandas as gpd
        g = gpd.read_file(ROOT / "data/nurnet_nuraghi_7167_v2.gpkg", layer="sites")
        smoke_sites = [str(u) for u in (a["sites"] or list(g["UID"]))[:smoke_n]]
    try:
        if a["faces_parquet"] is not None and not Path(a["faces_parquet"]).exists():
            if "stones7" in str(a["faces_parquet"]):
                raise RuntimeError("stones7 tables missing (prep R306)")
            say(f"face-table variant missing: building {a['faces_parquet']}")
            build_face_variant(a)
    except Exception as e:  # noqa: BLE001
        _record(a, smoke, status="failed", reason=f"derived-table build failed: {e}", finished_at=_now(),
                out_dir=str(d.relative_to(ROOT)))
        say(f"FAILED: {e}")
        return False
    spath, sname = write_scenario(a, smoke_sites)
    say(f"scenario {spath.relative_to(ROOT)}; seeds {seeds[0]}-{seeds[1]}; procs {procs}; out {d.relative_to(ROOT)}")
    _record(a, smoke, status="running", reason="", pid=os.getpid(), procs=procs, started_at=_now(),
            out_dir=str(d.relative_to(ROOT)), scenario_file=str(spath.relative_to(ROOT)))
    eng_b = a.get("engine") == "b"
    cmd = [sys.executable, str(ROOT / "scripts/run_seeds_parallel.py"), "--procs", str(procs),
           "--seeds", str(seeds[0]), str(seeds[1]), "--scenario", f"runs/{sname}", "--out", str(d)]
    if eng_b:  # D050: engine B workers (model_b.run); engine A's command is unchanged
        cmd[2:2] = ["--engine", "b"]
    t0 = time.time()
    try:
        rc = subprocess.call(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                             timeout=None if timeout_h is None else timeout_h * 3600)
        why = f"seed runner exit {rc}"
    except subprocess.TimeoutExpired:
        rc, why = -1, f"did not finish within {timeout_h} h (killed)"
    wall = time.time() - t0
    pr = json.loads((d / "parallel_run.json").read_text()) if (d / "parallel_run.json").exists() else {}
    n_exp = seeds[1] - seeds[0] + 1
    n_ok = len(list(d.glob("seed_*/island_b.json" if eng_b else "seed_*/island_s22.json")))
    common = dict(wall_s=round(wall, 1), procs=procs, peak_rss_mb_sum=pr.get("sum_peak_rss_mb"),
                  out_dir=str(d.relative_to(ROOT)), scenario_file=str(spath.relative_to(ROOT)), finished_at=_now(),
                  log=str((d / "runlist.log").relative_to(ROOT)))
    if rc != 0 or n_ok != n_exp:
        reason = f"{why}; {n_ok}/{n_exp} seeds written; see worker_w*.log and runlist.log"
        _record(a, smoke, status="failed", reason=reason, **common)
        say(f"FAILED: {reason}")
        return False
    sigs = {json.loads(f.read_text())["run_signature"] for f in d.glob("signature_w*.json")}
    if len(sigs) != 1:
        _record(a, smoke, status="failed", reason=f"workers report different run signatures {sigs}", **common)
        return False
    sig = sigs.pop()
    shutil.copyfile(sorted(d.glob("signature_w*.json"))[0], d / "signature.json")
    timing = {}
    for f in sorted(d.glob("timing_w*.json")):
        timing.update(json.loads(f.read_text())["seconds_per_seed"])
    (d / "timing.json").write_text(json.dumps({"procs": procs, "seconds_per_seed": timing}, indent=1))
    try:
        if eng_b:  # D050: engine-B summaries (summary_b.csv / .json, aggregate_b_sites.csv)
            subprocess.check_call([sys.executable, "-m", "model_b.summarise", str(d)],
                                  cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            sb = json.loads((d / "summary_b.json").read_text())
            s22 = {"island_mh": sb["island_mh"], "island_time": sb["island_days"]}
            import pandas as pd
            df = pd.read_csv(d / "summary_b.csv")
        else:
            subprocess.check_call([sys.executable, str(ROOT / "scripts/summarise_run.py"), str(d)],
                                  cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            subprocess.check_call([sys.executable, "-m", "model.aggregate", "--config", str(CONFIG),
                                   "--run", str(d)], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            s22, df = summarise_s22(d)
    except Exception as e:  # noqa: BLE001
        _record(a, smoke, status="failed", reason=f"summary failed: {e}", run_signature=sig, **common)
        say(f"FAILED summary: {e}")
        return False
    unfinished = int((~df["finished"].astype(bool)).sum())
    reason = "" if unfinished == 0 else (f"{unfinished}/{n_exp} seeds stopped at the safety stop before all sites "
                                         "finished")
    _record(a, smoke, status="done", reason=reason, run_signature=sig, seeds=list(seeds),
            island_mh_mean=s22["island_mh"]["mean"], island_time_mean=s22["island_time"]["mean"],
            **({"engine": "b", "island_time_unit": "days (section 22, engine B)"} if eng_b else {}), **common)
    say(f"DONE {cell_name(a)} wall {wall:.0f} s, peak RSS sum {pr.get('sum_peak_rss_mb')} MB, signature {sig}")
    log.close()
    return True


# =========================================================================== status
def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def status_rows(cells=None):
    cells = cells or all_cells()
    rows = read_rows()
    out = []
    by_row = {r["run_id"]: r for r in rows}
    for a in cells:
        rec = {}
        f = out_dir(a) / "run_record.json"
        if f.exists():
            rec = json.loads(f.read_text())
        r = {c: "" for c in STATUS_COLS}
        r.update(run_id=a["run_id"], cell=a["cell"], family=a["family"], scenario=a["scenario"])
        if a["klass"] == "prep":
            row = by_row[a["run_id"]]
            if a["run_id"] == "R306":
                rp = STONES7_DIR / "PREP_RECORD.json"
                if rp.exists():
                    j = json.loads(rp.read_text())
                    r.update(status="done", reason="preparation (built, not a model run); "
                             + ("approved" if STONES7_APPROVAL.exists() else "awaiting the lead's check before R308"),
                             wall_s=j.get("wall_s", ""), out_dir=str(STONES7_DIR.relative_to(ROOT)),
                             finished_at=j.get("built", ""))
                else:
                    r.update(status="not_done", reason="preparation: build with `scripts/runlist.py prep R306`")
            else:
                r.update(status="done", reason=f"preparation, not a model run: {row['sea_tables']}")
            out.append(r)
            continue
        if rec:
            st = rec.get("status", "")
            reason = rec.get("reason", "")
            if st == "running" and not _pid_alive(rec.get("pid")):
                st, reason = "failed", "driver process ended without a final record (see runlist.log)"
            if st == "not_done" and a["klass"] == "ready":
                st, reason = "not_done", "not yet run"
            r.update(status=st, reason=reason, wall_s=rec.get("wall_s", ""), procs=rec.get("procs", ""),
                     peak_rss_mb_sum=rec.get("peak_rss_mb_sum", ""), out_dir=rec.get("out_dir", ""),
                     run_signature=rec.get("run_signature", ""), finished_at=rec.get("finished_at", ""))
        else:
            r.update(status="not_done", reason=reason_of(a) or "not yet run")
        out.append(r)
    return out


def write_status():
    RES_DIR.mkdir(parents=True, exist_ok=True)
    rows = status_rows()
    with open(STATUS_TSV, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=STATUS_COLS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r[k] is None else r[k]) for k in STATUS_COLS})
    return rows


# =========================================================================== counts
def counts(cells=None):
    from collections import Counter
    rows = read_rows()
    cells = cells or [analyse(r, c, p) for r in rows for c, p in r["cells"]]
    keys = Counter()
    for r in rows:
        for _c, pairs in r["cells"]:
            for k, _v in pairs:
                keys[k] += 1
    by_class = Counter(a["klass"] for a in cells)
    model_rows = [r for r in rows if r["family"] != "preparation"]
    row_class = Counter()
    for r in model_rows:
        ks = {a["klass"] for a in cells if a["run_id"] == r["run_id"]}
        row_class["ready" if ks == {"ready"} else ("refused" if ks == {"refused"} else "/".join(sorted(ks)))] += 1
    mech_cells, mech_rows = Counter(), {}
    for a in cells:
        for m in a["missing"]:
            mech_cells[m] += 1
            mech_rows.setdefault(m, set()).add(a["run_id"])
    primary = Counter()
    for a in cells:
        if a["missing"]:
            secs = sorted({s for _m, s in a["missing"]}, key=lambda s: [float(x) if x.replace('.', '').isdigit() else 99
                                                                         for x in re.split(r"[-/ ]", s)[:1]])
            primary[secs[0]] += 1
    return {"rows": len(rows), "model_rows": len(model_rows), "cells": len(cells),
            "model_cells": sum(1 for a in cells if a["klass"] != "prep"), "distinct_keys": len(keys),
            "cells_by_class": dict(by_class), "model_rows_by_class": dict(row_class),
            "refusals_by_mechanism": {f"{m} (section {s})": {"cells": n, "rows": len(mech_rows[(m, s)])}
                                      for (m, s), n in sorted(mech_cells.items(), key=lambda x: (-x[1], x[0]))},
            "refused_cells_by_first_section": dict(sorted(primary.items())),
            "ready": [cell_name(a) for a in cells if a["klass"] == "ready"],
            "blocked": {cell_name(a): a["blocked"] for a in cells if a["klass"] == "blocked"},
            "face_variants": sorted({str(Path(a["faces_parquet"]).parent.name) for a in cells
                                     if a["klass"] == "ready" and a["faces_parquet"] is not None})}


# =========================================================================== CLI
def _select(run_id, cells_wanted=None):
    rows = [r for r in read_rows() if r["run_id"] == run_id]
    if not rows:
        sys.exit(f"unknown run_id {run_id}")
    r = rows[0]
    cs = [analyse(r, c, p) for c, p in r["cells"]]
    if cells_wanted:
        unknown = set(cells_wanted) - {a["cell"] for a in cs}
        if unknown:
            sys.exit(f"unknown cells {sorted(unknown)}")
        cs = [a for a in cs if a["cell"] in cells_wanted]
    return r, cs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list")
    s.add_argument("--family")
    s.add_argument("--class", dest="klass")
    s = sub.add_parser("check")
    s.add_argument("run_id")
    s = sub.add_parser("run")
    s.add_argument("run_id")
    s.add_argument("--cells", nargs="*")
    s.add_argument("--procs", type=int, default=None, help="default: auto_procs() inside the 8 GB cap")
    s.add_argument("--seeds", nargs=2, type=int, default=[1, 100])
    s.add_argument("--smoke", type=int, default=None, help="SMOKE TEST: first N sites (<= 50), results/runs_smoke/")
    s.add_argument("--force", action="store_true")
    s.add_argument("--timeout-h", type=float, default=None)
    s = sub.add_parser("prep")
    s.add_argument("run_id")
    s.add_argument("--workers", type=int, default=PREP_WORKERS)
    sub.add_parser("status")
    sub.add_parser("counts")
    a = ap.parse_args(argv)

    if a.cmd == "list":
        st = {(r["run_id"], r["cell"]): r for r in status_rows()}
        for c in all_cells():
            if a.family and c["family"] != a.family or a.klass and c["klass"] != a.klass:
                continue
            r = st[(c["run_id"], c["cell"])]
            print("\t".join([c["run_id"], c["cell"] or "-", c["family"], c["scenario"], c["klass"], r["status"],
                             r["reason"][:160]]))
    elif a.cmd == "check":
        r, cs = _select(a.run_id)
        print(f"{r['run_id']}  family={r['family']}  scenario={r['scenario']}  seeds={r['seeds']}")
        print(f"sea_tables: {r['sea_tables'] or '(none: no sea)'}")
        for c in cs:
            print(f"\n[{c['cell'] or 'single cell'}]  -> {c['klass'].upper()}")
            for k, v in sorted(c["overrides"].items()):
                print(f"  {k} = {json.dumps(v)}")
            if c["sites"]:
                print(f"  sites = {c['sites']}")
            for m, sec in c["missing"]:
                print(f"  NEEDS MECHANISM: {m} (section {sec})")
            for n in c["needs"]:
                print(f"  derived table: {n}")
            for n in c["notes"]:
                print(f"  note: {n}")
            if c.get("blocked"):
                print(f"  BLOCKED: {c['blocked']}")
            if c["klass"] == "ready":
                print(f"  scenario file: scenarios/runs/{cell_name(c)}.yaml -> {out_dir(c).relative_to(ROOT)}/")
                print(f"  processes (auto, 8 GB cap): {auto_procs(c['p'])}")
    elif a.cmd == "run":
        if a.smoke is not None and not (1 <= a.smoke <= 50):
            sys.exit("--smoke takes 1..50 sites")
        if a.smoke is None and a.seeds != [1, 100]:
            sys.exit("full runs use seeds 1-100 (RELEASE_NOTES); other seed ranges only with --smoke")
        r, cs = _select(a.run_id, a.cells)
        if r["family"] == "preparation":
            sys.exit(f"{a.run_id} is a preparation row: use `prep`")
        ok = True
        for c in cs:
            ok &= run_cell(c, a.procs, a.seeds, a.smoke, a.force, a.timeout_h)
            if a.smoke is None:
                write_status()
        sys.exit(0 if ok else 1)
    elif a.cmd == "prep":
        r, cs = _select(a.run_id)
        if a.run_id == "R306":
            prep_stones7(a.workers)
        elif r["family"] == "preparation":
            sys.exit(f"{a.run_id}: provided in {r['sea_tables']}; nothing to build (RELEASE_NOTES)")
        else:
            todo = {str(c["faces_parquet"]): c for c in cs if c["klass"] == "ready" and c["faces_parquet"] is not None
                    and "stones7" not in str(c["faces_parquet"])}
            if not todo:
                print(f"{a.run_id}: no face-table variant needed")
            for fp, c in todo.items():
                if Path(fp).exists():
                    print(f"{fp} exists")
                else:
                    build_face_variant(c, a.workers)
        write_status()
    elif a.cmd == "status":
        rows = write_status()
        from collections import Counter
        print(dict(Counter(r["status"] for r in rows)), f"-> {STATUS_TSV.relative_to(ROOT)}")
    elif a.cmd == "counts":
        print(json.dumps(counts(), indent=1))


if __name__ == "__main__":
    main()
