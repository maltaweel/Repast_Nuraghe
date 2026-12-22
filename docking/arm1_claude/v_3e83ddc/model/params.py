"""Parameter loading and scenario resolution.

Every numeric value comes from the parameter YAML (data/inputs/params/parameters_headline.yaml);
scenarios (scenarios/<name>.yaml) may override values by dotted key. Nothing is hard-coded here.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import yaml


def load_yaml(path):
    with open(path) as fh:
        return yaml.safe_load(fh)


# Keys that parameters_headline.yaml does not have but SCENARIOS.md section 2 defines and the model reads
# (wave 1, D041 / MODEL_CHOICES C31). Absent = the headline rule.
DEFINED_NEW_KEYS = {
    "time.start_rate",            # share of all sites started per season when unphased (SCENARIOS.md section 5)
    "work_party.builders_rule",   # 'fixed' (section 18); 'tower_formula' (section 3.2, wave 2)
    "work_party.builders_fixed",  # builders per site when builders_rule = fixed
    "stages.tech_rules",          # wave 2: none = Webster stages for every site, the tower-formula base (section 3)
    "cooperation.fixed_quarry_face",  # wave 2: face index fixed (0 = the cheapest by C03), no draws (section 4.4)
    "stages.lift_override",       # wave 3: stair | lever | ramp for every site (section 14.4)
}

# Wave 2 (D044): constants of SCENARIOS.md sections 3 and 7 that the parameter file does not have. A section is
# merged into the resolved parameters only when a scenario uses it, so the headline is unchanged.
WAVE2_CONSTANTS = Path(__file__).resolve().parent.parent / "scenarios" / "wave2_constants.yaml"
# Wave 3 (D049): constants of SCENARIOS.md sections 8-18 (w3const, ramp), merged only when a scenario uses them.
WAVE3_CONSTANTS = Path(__file__).resolve().parent.parent / "scenarios" / "wave3_constants.yaml"
# OP085 spec addenda (ADD-1): merged into every resolved parameter set (default of the headline), hashed via the
# resolved parameters into the run signature.
SPEC_ADDENDUM = Path(__file__).resolve().parent.parent / "scenarios" / "spec_addendum.yaml"


def wave3_sections(overrides):
    """Sections of wave3_constants.yaml a scenario's overrides need (D049)."""
    keys = dict(overrides or {})
    secs = []
    sw = any(k == "switch" or k.startswith("switch.") for k in keys)
    if sw or "stages.lift_override" in keys:
        secs.append("w3const")
    if (any(k.startswith("switch.lift_ramp") or k.startswith("ramp.") for k in keys)
            or keys.get("stages.lift_override") == "ramp"):
        secs.append("ramp")
    return secs


def wave2_sections(overrides):
    """Sections of wave2_constants.yaml a scenario's overrides need."""
    secs = []
    keys = dict(overrides or {})
    if "stages.tech_rules" in keys or keys.get("work_party.builders_rule") == "tower_formula":
        secs.append("tower_base")
    if any(k == "networks" or k.startswith("networks.") for k in keys):
        secs.append("networks")
    return secs


def apply_overrides(p, overrides):
    """Merge the spec addenda, the wave-2 / wave-3 constant sections a scenario needs, then apply its overrides
    (sorted by key)."""
    for s_, v_ in (load_yaml(SPEC_ADDENDUM) or {}).items():
        if s_ not in p:  # a resolved set (re-resolved by tests / runlist) keeps its values
            p[s_] = copy.deepcopy(v_)
            for k, v in sorted(((v_ or {}).get("replaces") or {}).items()):  # ADD-2: new defaults, before the row
                _set_dotted(p, k, v)
    secs = wave2_sections(overrides)
    if secs:
        const = load_yaml(WAVE2_CONSTANTS)
        for s in secs:
            if s in p:
                raise KeyError(f"wave-2 section {s!r} already in the parameter file")
            p[s] = copy.deepcopy(const[s])
    secs3 = wave3_sections(overrides)
    if secs3:
        const = load_yaml(WAVE3_CONSTANTS)
        for s in secs3:
            if s in p:
                raise KeyError(f"wave-3 section {s!r} already in the parameter file")
            p[s] = copy.deepcopy(const[s])
    if any(k == "switch" or k.startswith("switch.") for k in (overrides or {})) and "switch" not in p:
        p["switch"] = {}  # wave 3: one-switch mechanisms of sections 9-16 (free-form dicts)
    for k, v in sorted((overrides or {}).items()):
        _set_dotted(p, k, v)
    a4 = p.get("add4")
    if isinstance(a4, dict):  # ADD-4: a row that sets the quantity itself keeps its own rule (its flag off)
        for k in sorted(overrides or {}):
            for flag in ADD4_ROW_KEYS.get(k, ()):
                if f"add4.{flag}" not in (overrides or {}):
                    a4[flag] = False
        # D067 / spec addendum 6 E1: L3 (and L2, which has no effect there) apply only to rows with per-site tech
        # rules; tower-formula rows (stages.tech_rules = none, SCENARIOS 3 / 4.1) keep the tower-formula trip with
        # load_unload_h per crew member, unless the row sets the add4 flag itself.
        if is_tower_base(p):
            for flag in ("load_per_tonne", "bedrock_everywhere"):
                if f"add4.{flag}" not in (overrides or {}):
                    a4[flag] = False
    return p


# ADD-4 (docs/audit/ADD-4_logic_fixes.md; flags of scenarios/spec_addendum.yaml section add4, default off): row keys
# that set a quantity an ADD-4 item replaces -> the flag that the row switches off ("applies to every row unless a row
# sets the quantity itself"), unless the row sets that flag itself.
ADD4_ROW_KEYS = {
    "transport.long_min_haul_m": ("rails_cost_choice",),         # L1: the row's own rails threshold
    "stages.quarry_rule": ("bedrock_everywhere",),               # L2: the row's own technique rule
    "stages.quarry_ph_m3_scree": ("bedrock_everywhere",),        # L2: 'unless a row sets it'
    "transport.load_unload_h": ("load_per_tonne",),              # L3: 'rows that set their own loading keep it'
    "sea.transfer_h": ("sea_priced_as_charged",),                # L4: the row's own landing transfer
}


def is_tower_base(p):
    """SCENARIOS.md section 3: stages.tech_rules=none (parsed as null) selects the tower-formula base."""
    st = p["stages"]
    return "tech_rules" in st and st["tech_rules"] in (None, "none")


def _set_dotted(d, key, value):
    """Set a dotted key. Any nested key of the parameter file may be set; a dict value replaces the whole
    value at that key (SCENARIOS.md section 1). New keys only from DEFINED_NEW_KEYS."""
    parts = key.split(".")
    cur = d
    # section 7: tie-set dicts take any key; wave 3: switch.* dicts take any key (SCENARIOS.md sections 9-16)
    free = parts[0] in ("networks", "switch") and isinstance(d.get(parts[0]), dict)
    for p in parts[:-1]:
        if free and isinstance(cur, dict) and p not in cur:
            cur[p] = {}
        if not isinstance(cur, dict) or p not in cur:
            raise KeyError(f"override key {key!r}: section {p!r} not in parameter file")
        cur = cur[p]
    if not isinstance(cur, dict):
        raise KeyError(f"override key {key!r}: parent is not a mapping")
    if parts[-1] not in cur and key not in DEFINED_NEW_KEYS and not free:
        raise KeyError(f"override key {key!r} not in parameter file")
    cur[parts[-1]] = copy.deepcopy(value)


def resolve(params_path, scenario_path=None):
    """Return (params dict, scenario dict). The scenario's overrides are applied by dotted key."""
    p = load_yaml(params_path)
    scen = {"name": "headline", "overrides": {}}
    if scenario_path is not None:
        scen = load_yaml(scenario_path) or scen
        scen.setdefault("overrides", {})
    p = apply_overrides(copy.deepcopy(p), scen.get("overrides") or {})
    return p, scen


def find_scenario(root, name):
    path = Path(root) / "scenarios" / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"scenario {name!r} not found at {path}")
    return path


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
    """D086 (OP261): SHA256 (first 12 hex) of the engine's own source, every *.py / *.yaml file of the package
    directory (sorted relative paths + bytes; __pycache__ excluded). Two code versions differ in at least one byte,
    so they give different code versions; no hand-kept constant can go stale."""
    root = Path(pkg_dir) if pkg_dir is not None else Path(__file__).resolve().parent
    h = hashlib.sha256()
    for f in sorted(x for x in root.rglob("*") if x.is_file() and x.suffix in CODE_FILE_SUFFIXES
                    and "__pycache__" not in x.parts):
        h.update(f.relative_to(root).as_posix().encode() + b"\0")
        h.update(f.read_bytes() + b"\0")
    return h.hexdigest()[:12]


def run_signature(params, scenario, input_hashes, code=None):
    """Short hash of resolved params + scenario + input SHA256s (INTERFACE part B) + the engine's code version
    (D086, OP261: before this, two code versions gave the same signature)."""
    code = code_version() if code is None else code
    blob = canonical_json({"params": params, "scenario": scenario, "inputs": input_hashes, "code": code})
    return hashlib.sha256(blob.encode()).hexdigest()[:12]
