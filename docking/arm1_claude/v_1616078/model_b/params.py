"""Engine B parameter resolution: parameters_headline.yaml + model_b/constants.yaml (`daybased`, `ramp`, then the
spec `addenda`, e.g. ADD-2 transport.min_haul_flatm = 15) + row overrides (applied last, so a row's own value wins).

Scenario files are the YAML written by scripts/runlist.py (name, run_id, family, scenario, overrides as a flat
dict of dotted keys, sea_tables, optional sites). B01/B02 (docs/MODEL_CHOICES_B.md): the headline's phasing
(time.phase_frac 0.1) and sea speed (sea.sea_kn 2) are NOT inherited: engine B starts every site on day 1 and has
no sea unless the row itself sets time.phase_frac / sea.sea_kn.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import yaml

CONSTANTS = Path(__file__).resolve().parent / "constants.yaml"

LIT_VALUES = {
    "quarry": {"webster", "scree", "joints_low", "joints_high"},
    "dress": {"webster", "none", "fine"},
    "lift": {"webster", "lever", "stair", "ramp"},
    "haul": {"base", "mu0.38", "mu0.1", "mu0.05", "mu0.5", "buildstone", "buildstone_mu0.1", "complexfar"},
}
MU_VALUES = (0.05, 0.1, 0.3, 0.38, 0.5)


ADD4_FLAGS = ("rails_cost_choice", "bedrock_everywhere", "load_per_tonne", "sea_priced_as_charged")


def add4_on(p, flag):
    """ADD-4 flag (default OFF; constants.yaml addenda.add4, row key add4.<flag>)."""
    if flag not in ADD4_FLAGS:
        raise KeyError(flag)
    return bool((p.get("add4") or {}).get(flag, False))


def load_ph_per_t(p):
    """ADD-4 L3 per-tonne load + unload rate in effect: transport.load_ph_per_t when add4.load_per_tonne, else 0."""
    return float(p["transport"].get("load_ph_per_t", 0.0)) if add4_on(p, "load_per_tonne") else 0.0


def load_yaml(path):
    with open(path) as fh:
        return yaml.safe_load(fh)


def _set_dotted(d, key, value, create=False):
    """Set a dotted key. `create` (spec addenda only) may add a NEW leaf to an existing section (ADD-4:
    transport.rail_lay_mh_per_m, transport.load_ph_per_t are not in parameters_headline.yaml)."""
    parts = key.split(".")
    cur = d
    for k in parts[:-1]:
        if not isinstance(cur, dict) or k not in cur:
            raise KeyError(f"engine B override {key!r}: {k!r} is not a section")
        cur = cur[k]
    if parts[-1] not in cur and not create:
        raise KeyError(f"engine B override {key!r} is not a parameter (headline or model_b/constants.yaml)")
    cur[parts[-1]] = copy.deepcopy(value)


def resolve(params_path, scenario_path):
    """Return (p, scen). p = headline + daybased constants + overrides; scen = the scenario dict."""
    p = load_yaml(params_path)
    scen = load_yaml(scenario_path) if scenario_path else {"name": "daybased", "overrides": {"engine": "daybased"}}
    scen.setdefault("overrides", {})
    ov = dict(scen["overrides"] or {})
    eng = ov.pop("engine", "daybased")
    if eng != "daybased":
        raise ValueError(f"engine B scenario must have engine=daybased, got {eng!r}")
    p = copy.deepcopy(p)
    const = load_yaml(CONSTANTS)
    p["daybased"] = copy.deepcopy(const["daybased"])
    # section-2 key ramp.earth_density_kg_m3 (default 1600; D056 / OP085 B7): headline value if present, else default
    p["ramp"] = {**copy.deepcopy(const["ramp"]), **(p.get("ramp") or {})}
    # spec addenda (constants.yaml `addenda`; ADD-2 min_haul_flatm 15, D057): over the headline, under the row
    addenda = copy.deepcopy(const.get("addenda") or {})
    for name in sorted(addenda):
        if name == "add4":  # ADD-4 flag block -> top-level section `add4` (row key add4.<flag>)
            p["add4"] = copy.deepcopy(addenda[name])
            continue
        for k, v in sorted(addenda[name].items()):
            _set_dotted(p, k, v, create=True)
    p["addenda"] = addenda
    p["time"]["phase_frac"] = None   # B01: all sites start on day 1 unless the row sets time.phase_frac
    p["sea"]["sea_kn"] = None        # B02: no sea unless the row sets sea.sea_kn
    for k, v in sorted(ov.items()):
        if k == "sites":
            continue
        if k.startswith("daybased.lit.") and v is None:
            v = "none"  # runlist parses the value `none` as null; daybased.lit.dress=none is the string value (19.5)
        _set_dotted(p, k, v)
    validate(p)
    # D066 (the lead, 5 Nov, scope of addendum 4): L2 and L3 apply to the season-based engine only. In engine B both
    # flags are inert: every row keeps its own quarry rule and its own load_unload_h exactly as before addendum 4,
    # whatever the defaults or the row's add4 keys say.
    p.setdefault("add4", {})
    p["add4"]["bedrock_everywhere"] = False
    p["add4"]["load_per_tonne"] = False
    # ADD-4 L3 (flag add4.load_per_tonne): the per-crew-member load_unload_h is 0; "Rows that set their own loading
    # keep it": a row with its own transport.load_unload_h keeps it and gets no per-tonne loading on top (unless it
    # sets transport.load_ph_per_t as well).
    if add4_on(p, "load_per_tonne"):
        if "transport.load_unload_h" not in ov:
            p["transport"]["load_unload_h"] = 0.0
        elif "transport.load_ph_per_t" not in ov:
            p["transport"]["load_ph_per_t"] = 0.0
    return p, scen


def validate(p):
    b = p["daybased"]
    lit = b["lit"]
    for k, allowed in LIT_VALUES.items():
        if lit[k] not in allowed:
            raise ValueError(f"daybased.lit.{k}={lit[k]!r} not in {sorted(allowed)}")
    if not any(abs(float(lit["mu"]) - m) < 1e-12 for m in MU_VALUES):
        raise ValueError(f"daybased.lit.mu={lit['mu']} not one of {MU_VALUES}")
    if b["lit_rules"] not in (None, "realistic", "realistic_oxen"):
        raise ValueError(f"daybased.lit_rules={b['lit_rules']!r}")
    if not 0.0 <= float(b["p_coop"]) <= 1.0:
        raise ValueError("daybased.p_coop outside [0, 1]")
    if b["site_coop_prob"] is not None and not 0.0 <= float(b["site_coop_prob"]) <= 1.0:
        raise ValueError("daybased.site_coop_prob outside [0, 1]")
    rho = p["ramp"]["earth_density_kg_m3"]
    if isinstance(rho, bool) or not isinstance(rho, (int, float)) or not rho > 0:
        raise ValueError(f"ramp.earth_density_kg_m3={rho!r} must be a positive number")
    mh = p["transport"]["min_haul_flatm"]
    if isinstance(mh, bool) or not isinstance(mh, (int, float)) or not mh >= 0:
        raise ValueError(f"transport.min_haul_flatm={mh!r} must be a number >= 0")
    a4 = p.get("add4")
    if not isinstance(a4, dict) or set(a4) != set(ADD4_FLAGS):
        raise ValueError(f"add4 must hold exactly the flags {ADD4_FLAGS}, got {a4!r}")
    for k, v in a4.items():
        if not isinstance(v, bool):
            raise ValueError(f"add4.{k}={v!r} must be true or false")
    for k in ("rail_lay_mh_per_m", "load_ph_per_t", "load_unload_h"):
        v = p["transport"].get(k, 0.0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v >= 0:
            raise ValueError(f"transport.{k}={v!r} must be a number >= 0")
    if int(b["household_size"]) < 1:
        raise ValueError("daybased.household_size < 1")
    pf = p["time"]["phase_frac"]
    if pf is not None and float(pf) not in (0.1, 0.2, 1.0):
        raise ValueError(f"engine B: time.phase_frac={pf} (19.1 defines 0.1 and 0.2; 1 = one cohort)")


def is_literature(p, scen):
    """Section 22: literature runs write mh_quarry, mh_dress, mh_build, mh_lift, ox_h (B20)."""
    if scen.get("family") == "daybased_literature":
        return True
    return any(k.startswith("daybased.lit") for k in (scen.get("overrides") or {}))


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


CODE_FILE_SUFFIXES = (".py", ".yaml")


def code_version(pkg_dir=None):
    """D086 (OP261): SHA256 (first 12 hex) of engine B's own source, every *.py / *.yaml file of model_b/ (sorted
    relative paths + bytes; __pycache__ excluded)."""
    root = Path(pkg_dir) if pkg_dir is not None else Path(__file__).resolve().parent
    h = hashlib.sha256()
    for f in sorted(x for x in root.rglob("*") if x.is_file() and x.suffix in CODE_FILE_SUFFIXES
                    and "__pycache__" not in x.parts):
        h.update(f.relative_to(root).as_posix().encode() + b"\0")
        h.update(f.read_bytes() + b"\0")
    return h.hexdigest()[:12]


def run_signature(p, scen, hashes, code=None):
    code = code_version() if code is None else code  # D086 (OP261): the code version is part of the signature
    blob = canonical_json({"engine": "B", "params": p, "scenario": scen, "inputs": hashes, "code": code})
    return hashlib.sha256(blob.encode()).hexdigest()[:12]
