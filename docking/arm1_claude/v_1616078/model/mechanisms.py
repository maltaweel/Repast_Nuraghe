"""Pure mechanism functions (no MPI, no agent state). Each one maps to a rule in PARAMETERS.md.

All numbers come from the resolved parameter dict `p` and the derived dict `d` (model/derived.py).
"""
from __future__ import annotations

import math
import re

import numpy as np

STAGES_SKILL = ("quarry", "dress", "build")


# --------------------------------------------------------------------------- random streams
def uid_int(uid: str) -> int:
    """Numeric part of the site UID (e.g. NID9067800 -> 9067800)."""
    m = re.search(r"(\d+)", str(uid))
    if not m:
        raise ValueError(f"UID {uid!r} has no numeric part")
    return int(m.group(1))


def stream_spec(text):
    """Parse 'default_rng([seed, uid_int, 7])' (as written in the parameter file) into a token list."""
    m = re.search(r"default_rng\(\[([^\]]*)\]\)", str(text))
    if not m:
        raise ValueError(f"cannot parse stream definition {text!r}")
    toks = [t.strip() for t in m.group(1).split(",")]
    return [int(t) if t.lstrip("-").isdigit() else t for t in toks]


def make_stream(spec, **names):
    """Build numpy default_rng from a parsed spec, substituting named tokens (seed, uid_int, k)."""
    return np.random.default_rng([names[t] if isinstance(t, str) else t for t in spec])


_SPEC_CACHE = {}


def _spec(p, section, key):
    k = (section, key, str(p[section][key]))
    if k not in _SPEC_CACHE:
        _SPEC_CACHE[k] = stream_spec(p[section][key])
    return _SPEC_CACHE[k]


def site_stream(p, seed, uidn):
    return make_stream(_spec(p, "seeds", "site_stream"), seed=seed, uid_int=uidn)


def decision_stream(p, seed, uidn):
    return make_stream(_spec(p, "seeds", "decision_stream"), seed=seed, uid_int=uidn)


def run_stream(p, seed):
    return make_stream(_spec(p, "seeds", "run_stream"), seed=seed)


def phase_stream(seed, p):
    return np.random.default_rng([seed, int(p["time"]["phase_stream"])])


def ceiling_stream(p, seed, k):
    """default_rng([seed, 31337, k]) as stated in work_party.population_ceiling_redraw."""
    return make_stream(_spec(p, "work_party", "population_ceiling_redraw"), seed=seed, k=k)


# --------------------------------------------------------------------------- work party
def residents_range(p, towers):
    tab = p["work_party"]["residents_by_towers"]
    lo, hi = tab[min(max(int(towers), 1), len(tab)) - 1]
    return float(lo), float(hi)


def draw_residents(rng, p, towers):
    lo, hi = residents_range(p, towers)
    return float(rng.uniform(lo, hi))


def tower_base(p):
    """SCENARIOS.md section 3: stages.tech_rules=none (null) = the tower-formula base (wave 2, D044)."""
    st = p["stages"]
    return "tech_rules" in st and st["tech_rules"] in (None, "none")


def first_site_draw(rng, p, towers):
    """The first draw of the site stream: residents (headline) or the builders factor U (tower formula, 3.2).
    Both are one uniform draw; the block draws follow."""
    if p["work_party"].get("builders_rule") == "tower_formula":
        lo, hi = p["tower_base"]["builders_factor"]
        return float(rng.uniform(lo, hi))
    return draw_residents(rng, p, towers)


def tower_formula_builders(p, towers, u):
    """SCENARIOS.md 3.2: B = int(min(200, max(50, round(round(50 + 25 (TWR_N - 1)) U)))), round half to even."""
    tb = p["tower_base"]
    lo, hi = tb["builders_clamp"]
    b0 = round(tb["builders_base"] + tb["builders_per_extra_tower"] * (int(towers) - 1))
    return int(min(hi, max(lo, round(b0 * u))))


def draw_defectors(p, seed, n):
    """SCENARIOS.md 4.1: round(defector_frac N) sites drawn on the run stream (seeds.run_stream) after the start
    permutation, without replacement. Returns a bool array (all False when defector_frac = 0: no draw)."""
    out = np.zeros(n, dtype=bool)
    k = int(round(float(p["cooperation"]["defector_frac"]) * n))
    if k > 0:
        rng = run_stream(p, seed)
        rng.permutation(n)  # the start permutation comes first on this stream
        out[rng.choice(n, k, replace=False)] = True
    return out


def builders_from_residents(p, residents):
    """builders = max(1, floor(adult_share x residents + 0.5)) (headline rule, builders_rule absent).
    builders_rule = fixed (SCENARIOS.md section 18): builders_fixed per site; the residents draw is still made."""
    rule = p["work_party"].get("builders_rule")
    if rule == "fixed":
        return int(p["work_party"]["builders_fixed"])
    if rule is not None:
        raise NotImplementedError(f"work_party.builders_rule={rule!r} is not implemented (SCENARIOS.md section 3.2)")
    return max(1, int(math.floor(p["work_party"]["adult_share"] * residents + 0.5)))


def apply_population_ceiling(p, seed, towers_list, residents):
    """Ceiling on the residents of a set of communities (list order = canonical order; ADD-4 S3: model/sim.py passes
    every community that exists, started or waiting).

    If sum(residents) > ceiling: redraw all residents from default_rng([seed, 31337, k]) for k = 1..100
    (in cohort order), accept the first redraw at or below the ceiling; if none is, take the k = 100 draw
    and scale it down proportionally to the ceiling. Returns (residents, k_used or 0, scaled flag).
    """
    if p["work_party"]["population_ceiling"] is None:  # population_ceiling = none (SCENARIOS.md section 8)
        return list(residents), 0, False
    ceil_ = float(p["work_party"]["population_ceiling"])
    res = list(residents)
    if sum(res) <= ceil_:
        return res, 0, False
    m = re.search(r"k\s*=\s*(\d+)\s*\.\.\s*(\d+)", p["work_party"]["population_ceiling_redraw"])
    k_lo, k_hi = int(m.group(1)), int(m.group(2))
    for k in range(k_lo, k_hi + 1):
        rng = ceiling_stream(p, seed, k)
        res = [draw_residents(rng, p, t) for t in towers_list]
        if sum(res) <= ceil_:
            return res, k, False
    f = ceil_ / sum(res)
    return [r * f for r in res], k_hi, True


# --------------------------------------------------------------------------- stone and blocks
def density(p, cls):
    return float(p["stone"]["density_kg_m3"].get(cls, p["stone"]["webster_density_kg_m3"]))


def mass_factor(p, cls):
    if not p["stone"]["density_on"] or tower_base(p):  # 3.1: block mass factor = 1 on the tower-formula base
        return 1.0
    return density(p, cls) / float(p["stone"]["webster_density_kg_m3"])


def hardness(p, cls):
    return float(p["stone"]["hardness"].get(cls, 1.0))


def draw_blocks(rng, p, towers, mf, vf=1.0, tonnes=None):
    """Lognormal(log(median x mf), sigma) clipped to [min x mf, max x mf], drawn one by one until the
    cumulative mass reaches tonnes_per_tower x towers x mf (the crossing block is included).
    Blocks are assigned to towers in draw order: block j goes to tower floor(cum_before_j / per-tower target).
    Wave 3 (D049): vf scales the per-tower target (10.2 / 14.7 / 14.9 / 14.13; vf = 1.0 is exact); `tonnes` replaces
    tonnes_per_tower (12, extra masonry units). Returns (masses kg, tower index per block)."""
    s = p["stone"]
    target_tower = (s["tonnes_per_tower"] if tonnes is None else tonnes) * 1000.0 * mf * vf
    target = target_tower * towers
    mu = math.log(s["block_median_kg"] * mf)
    lo, hi = s["block_min_kg"] * mf, s["block_max_kg"] * mf
    # Batched draws give the same values as one-by-one draws; the stream is not used after the blocks.
    batch = max(64, int(1.2 * target / (s["block_median_kg"] * mf * math.exp(s["block_sigma"] ** 2 / 2))))
    parts, total = [], 0.0
    while True:
        m = np.clip(rng.lognormal(mu, s["block_sigma"], batch), lo, hi)
        parts.append(m)
        total += float(m.sum())
        if total >= target:
            break
    masses = np.concatenate(parts)
    cum = np.cumsum(masses)
    n = int(np.searchsorted(cum, target, side="left")) + 1  # first index with cum >= target, inclusive
    # OP085 run-time fix: a copy of the trimmed blocks, so the (larger) batch buffer is freed with `parts`
    masses = masses[:n].copy()
    before = np.concatenate(([0.0], cum[:n - 1]))
    tower_of = np.minimum((before // target_tower).astype(np.int64), towers - 1)
    return masses, tower_of


def draw_blocks_sequential(rng, p, towers, mf):
    """Reference one-by-one implementation of the block rule (used by the tests)."""
    s = p["stone"]
    target_tower = s["tonnes_per_tower"] * 1000.0 * mf
    target = target_tower * towers
    mu = math.log(s["block_median_kg"] * mf)
    lo, hi = s["block_min_kg"] * mf, s["block_max_kg"] * mf
    masses, tower_of, cum = [], [], 0.0
    while cum < target:
        m = min(max(float(rng.lognormal(mu, s["block_sigma"])), lo), hi)
        tower_of.append(min(int(cum // target_tower), towers - 1))
        masses.append(m)
        cum += m
    return np.array(masses), np.array(tower_of, dtype=np.int64)


def split_counts(masses, pull_kg, party, payload_kg=None):
    """Fewest equal pieces k per block so that ceil(mass/k/pull) <= party (and mass/k <= payload on sea faces)."""
    k = np.maximum(1, np.ceil(masses / (pull_kg * party))).astype(np.int64)
    if payload_kg is not None:
        k = np.maximum(k, np.ceil(masses / payload_kg).astype(np.int64))
    # guard against floating rounding at the boundary
    while True:
        bad = np.ceil(masses / k / pull_kg) > party
        if payload_kg is not None:
            bad |= (masses / k) > payload_kg
        if not bad.any():
            return k
        k = k + bad.astype(np.int64)


def crews(piece_masses, pull_kg):
    return np.ceil(piece_masses / pull_kg)


# --------------------------------------------------------------------------- stage labour (before learning)
def add4(p):
    """The ADD-4 flag block (scenarios/spec_addendum.yaml section add4; every flag default off)."""
    return p.get("add4") or {}


def add4_on(p, flag):
    return bool(add4(p).get(flag))


def quarry_technique(p, on_outcrop):
    """The quarry rule of a site (PARAMETERS.md 19: joints on the outcrop, scree off it). ADD-4 L2 (flag
    add4.bedrock_everywhere; 'assume no loose stones'): bedrock along joints at every site, on or off its outcrop."""
    if add4_on(p, "bedrock_everywhere"):
        return "joints_low"
    return p["stages"]["quarry_rule"]["on_outcrop" if on_outcrop else "off_outcrop"]


def quarry_base_ph(p, d, on_outcrop, cls):
    st = p["stages"]
    rule = quarry_technique(p, on_outcrop)
    rate = st["quarry_ph_m3_joints_low"] if rule == "joints_low" else st["quarry_ph_m3_scree"]
    return rate * d["stone_m3_per_tower"] * hardness(p, cls)


def dress_base_ph(p, d, towers, cls):
    st = p["stages"]
    if towers <= st["dress_none_max_towers"]:
        return 0.0
    ph = d["dress_ph_per_tower_webster"]
    if towers >= st["dress_fine_min_towers"] and towers >= st["fine_min_towers"]:
        ph += d["facade_extra_ph_per_tower"]
    return ph * hardness(p, cls)


def build_base_ph(d):
    return d["build_ph_per_tower"]


def lift_rule(p, site_type):
    lr = p["stages"]["lift_rule"]
    return lr["by_type"].get(site_type, lr["default"])


def lift_ph_per_piece(p, d, site_type):
    return d["lift_ph_per_piece_lever"] if lift_rule(p, site_type) == "lever" else d["lift_ph_per_piece_stair"]


def learning_factor(p, t):
    if not p["stages"]["learning_on"] or tower_base(p):  # 3.1: no within-site learning on the tower base
        return 1.0
    return (1.0 - p["stages"]["learning_rate"]) ** t


def skill_factor(p, d, n_done):
    # 3.1 / ADD-7b: the skill curve applies whatever specialisation is, on every base (without specialisation only
    # the stage credits the community earns as owner count towards n_done, see Community.task_done_credit)
    return (1.0 + n_done) ** d["skill_exponent"]


def owner_factor(p, d, t, n_done):
    """Owner: the larger discount (smaller multiplier) of within-site learning and skill, never both."""
    return min(learning_factor(p, t), skill_factor(p, d, n_done))


# --------------------------------------------------------------------------- transport
def load_unload_h(p):
    """Load + unload time per crew member and trip: transport.load_unload_h; 0 under ADD-4 L3 (add4.load_per_tonne:
    the loading is per tonne, load_mh)."""
    return 0.0 if add4_on(p, "load_per_tonne") else p["transport"]["load_unload_h"]


def transfer_h(p):
    """Transfer per crew member at each landing of a sea trip: sea.transfer_h; 0 under ADD-4 L4
    (add4.sea_priced_as_charged: a load + unload per tonne at each landing, sea_load_mh)."""
    return 0.0 if add4_on(p, "sea_priced_as_charged") else p["sea"]["transfer_h"]


def trip_h_land(p, C, L):
    tr = p["transport"]
    mh = tr["min_haul_flatm"]
    return max(C, mh) / tr["drag_speed_ms"] / 3600.0 + max(L, mh) / tr["return_walk_ms"] / 3600.0 + load_unload_h(p)


def trip_h_leg(p, C, L):
    """A relay leg: half of the load/unload time, no minimum haul."""
    tr = p["transport"]
    return C / tr["drag_speed_ms"] / 3600.0 + L / tr["return_walk_ms"] / 3600.0 + load_unload_h(p) / 2.0


def trip_h_sea_parts(p, d, C1, L1, C2, L2, sea_km):
    """(land part, boat part) of the per-crew sea trip (sea_trip_formula): the two land drag legs, walks back and
    the transfer at each landing; the boat out loaded and back empty scaled by the boat factor."""
    tr, sea = p["transport"], p["sea"]
    mh = tr["min_haul_flatm"]
    land = ((max(C1, mh) + max(C2, mh)) / tr["drag_speed_ms"] / 3600.0
            + (max(L1, mh) + max(L2, mh)) / tr["return_walk_ms"] / 3600.0
            + 2.0 * transfer_h(p))
    boat = d["boat_factor"] * 2.0 * sea_km * 1000.0 / (sea["sea_kn"] * sea["knot_ms"]) / 3600.0
    return land, boat


def trip_h_sea(p, d, C1, L1, C2, L2, sea_km):
    land, boat = trip_h_sea_parts(p, d, C1, L1, C2, L2, sea_km)
    return land + boat


def sea_transport_mh(p, d, face, pieces, land_pull=None):
    """OP085 O8 (PARAMETERS.md 141, sea_face_crews): land legs (drag, walk back, transfers) crewed at mu_short
    (f_person_kgf / mu_short), the boat leg crewed at transport.pull_kg_per_person (the boat factor is defined per
    100 kg/person), separately. Returns (haul MH, hoist MH).
    ADD-4 L4: a land leg on the site's rails rule (face['leg_rails'], set by model/inputs.py apply_site_rule where the
    sea table gives the leg's mu-0.1 cost) is crewed at f_person_kgf / mu_long on its rails cost, the transfer at its
    landing by the same crews; ADD-4 L3: plus one load + unload per tonne at each landing (sea_load_mh)."""
    lr = face.get("leg_rails") or (False, False)
    boat_mh = float(np.sum(crews(pieces, p["transport"]["pull_kg_per_person"])))
    if land_pull is not None or not (lr[0] or lr[1]):
        land, boat = trip_h_sea_parts(p, d, face["C1"], face["L1"], face["C2"], face["L2"], face["sea_km"])
        lp = d["pull_kg_per_person_short"] if land_pull is None else land_pull
        mh = float(np.sum(crews(pieces, lp))) * land + boat_mh * boat
    else:
        tr = p["transport"]
        mh_ = tr["min_haul_flatm"]
        _land, boat = trip_h_sea_parts(p, d, face["C1"], face["L1"], face["C2"], face["L2"], face["sea_km"])
        mh = boat_mh * boat
        for k, rails in ((1, lr[0]), (2, lr[1])):
            C = face[f"C{k}_rails"] if rails else face[f"C{k}"]
            pull = d["pull_kg_per_person_long"] if rails else d["pull_kg_per_person_short"]
            leg = (max(C, mh_) / tr["drag_speed_ms"] + max(face[f"L{k}"], mh_) / tr["return_walk_ms"]) / 3600.0 \
                + transfer_h(p)
            mh += float(np.sum(crews(pieces, pull))) * leg
    mh += sea_load_mh(p, pieces)
    hoist = d["hoist_ph_per_block_m"] * face["hoist_m"] * len(pieces)
    return mh, float(hoist)


# --------------------------------------------------------------------------- ADD-4 L3: loading per tonne
def load_rate(p, sea=False):
    """Load + unload person-hours per tonne moved (add4.load_ph_per_t): land trips under ADD-4 L3
    (add4.load_per_tonne), the landings of a sea trip under L4 (add4.sea_priced_as_charged); else 0."""
    a = add4(p)
    if a.get("sea_priced_as_charged" if sea else "load_per_tonne") and a.get("load_ph_per_t") is not None:
        return float(a["load_ph_per_t"])
    return 0.0


def load_mh(p, pieces, part=1.0):
    """ADD-4 L3: load + unload labour of a trip = load_ph_per_t x tonnes moved (part 0.5 on each relay leg)."""
    r = load_rate(p)
    return r * float(np.sum(pieces)) / 1000.0 * part if r else 0.0


def sea_load_mh(p, pieces):
    """ADD-4 L4 (loading per L3): a sea trip loads and unloads at each of its two landings (the two transfers of the
    sea_trip_formula): 2 x load_ph_per_t x tonnes."""
    r = load_rate(p, sea=True)
    return 2.0 * r * float(np.sum(pieces)) / 1000.0 if r else 0.0


# --------------------------------------------------------------------------- ADD-4 L1: rails as a choice with a cost
def land_mu(p, L_m):
    tr = p["transport"]
    return tr["mu_long"] if L_m > tr["long_min_haul_m"] else tr["mu_short"]


def rails_by_cost(p):
    """ADD-4 L1 applies (add4.rails_cost_choice: rails = the cheaper rule, not the long_min_haul_m threshold)."""
    a = add4(p)
    return bool(a.get("rails_cost_choice")) and a.get("rail_lay_mh_per_m") is not None


def _phi(x):
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


_EC_CACHE = {}


def expected_crews_per_kg(p, mf, pull):
    """E[ceil(m / pull)] / E[m] for one block of the block rule (lognormal(log(median x mf), sigma) clipped to
    [min x mf, max x mf]), in closed form: the expected crew-trips per kg of stone hauled (no seed)."""
    s = p["stone"]
    key = (float(mf), float(pull), s["block_median_kg"], s["block_sigma"], s["block_min_kg"], s["block_max_kg"])
    if key in _EC_CACHE:
        return _EC_CACHE[key]
    mu, sg = math.log(s["block_median_kg"] * mf), float(s["block_sigma"])
    lo, hi = s["block_min_kg"] * mf, s["block_max_kg"] * mf
    a, b = (math.log(lo) - mu) / sg, (math.log(hi) - mu) / sg
    em = lo * _phi(a) + hi * (1.0 - _phi(b)) + math.exp(mu + sg * sg / 2.0) * (_phi(b - sg) - _phi(a - sg))
    ec, k = 0.0, 0
    while k * pull < hi:  # E[ceil(X)] = sum_k>=0 P(X > k), X = m / pull
        x = k * pull
        ec += 1.0 if x < lo else 1.0 - _phi((math.log(x) - mu) / sg)
        k += 1
    _EC_CACHE[key] = ec / em
    return ec / em


def route_rule_mh(p, towers, mf, C, L, pull, rails):
    """ADD-4 L1: transport MH of all the site's towers on one route under one rule: expected crew-trips (block rule,
    tonnes_per_tower x towers x mf) x trip_h_land(C, L), plus loading (L3, the same under both rules), plus for rails
    rail_lay_mh_per_m x the route's real length (lay_length; paid once per site route)."""
    kg = float(p["stone"]["tonnes_per_tower"]) * 1000.0 * float(mf) * int(towers)
    mh = kg * expected_crews_per_kg(p, mf, pull) * trip_h_land(p, C, L) + load_rate(p) * kg / 1000.0
    if rails:
        mh += float(add4(p)["rail_lay_mh_per_m"]) * lay_length(p, L)
    return mh


def lay_length(p, L):
    """Real length of a whole route for the rail laying: max(L, min_haul_flatm) (PARAMETERS.md 112: the minimum haul
    applies to whole routes, both the flat-m and the real-m term; a site on its outcrop hauls min_haul_flatm)."""
    return max(float(L), float(p["transport"]["min_haul_flatm"]))


def choose_rails(p, towers, mf, C038, C01, L):
    """ADD-4 L1: True if rails (mu_long crews on the mu-0.1 cost, plus laying) is strictly cheaper than dry ground
    (mu_short crews on the mu_short cost C038) for the site's towers on this route. Returns (rails, dry MH, rails MH)."""
    tr = p["transport"]
    dry = route_rule_mh(p, towers, mf, C038, L, pull_for_mu(p, tr["mu_short"]), False)
    rail = route_rule_mh(p, towers, mf, C01, L, pull_for_mu(p, tr["mu_long"]), True)
    return rail < dry, dry, rail


def rail_lay_mh(p, face, towers):
    """ADD-4 L1: a tower's share of the rail laying of its face's route: rail_lay_mh_per_m x real route length / TWR_N
    (paid once per site route, shared equally over the site's towers); sea faces: the land legs on rails (L4)."""
    if not rails_by_cost(p):
        return 0.0
    lay = float(add4(p)["rail_lay_mh_per_m"])
    if face["mode"] == "land":
        return lay * lay_length(p, face["L"]) / int(towers) if face.get("rails") else 0.0
    lr = face.get("leg_rails") or (False, False)
    return lay * (lay_length(p, face["L1"]) * lr[0] + lay_length(p, face["L2"]) * lr[1]) / int(towers)


def pull_for_mu(p, mu):
    return p["transport"]["f_person_kgf"] / mu


def relay_eligible(p, face):
    """OP085 O23: 'no relay on routes cheaper than relay_min_flatm' (PARAMETERS.md 159): C03 >= 300 qualifies."""
    return (p["cooperation"]["requests"] and face["mode"] == "land"
            and face["C03"] >= p["cooperation"]["relay_min_flatm"])


def face_key(face):
    """OP085 O6 / O15: a face is an outcrop region: a land face's face_id, a reference sea face's mapped region
    (scripts/prep_sea_regions.py); an unmapped sea face is a region of its own."""
    r = face.get("region", face["face_id"] if face["mode"] == "land" else None)
    if r is None:
        return (face["mode"], face["face_id"])
    return ("region", int(r))


def near_site(p, faces):
    """Spec addendum ADD-1 (supervisor 2026-11-05 11:43): a site whose dry-ground route to its rank-0 land face
    (face 0) is at most addendum.near_site_fixed_face_m (1000 m, the rails threshold quantity of PARAMETERS.md 22)
    always quarries from face 0."""
    thr = (p.get("addendum") or {}).get("near_site_fixed_face_m")
    if thr is None or not faces or faces[0]["mode"] != "land":
        return False
    # D058 / spec addendum 3: the site's own dry-ground route length (site_L038, set by model/run.py from
    # site_rails_mu038.csv), not face 0's length on the mu 0.3 surface; face 0's L only where no table is loaded
    return float(faces[0].get("site_L038", faces[0]["L"])) <= float(thr)


def lift_course_rates(p, d, rule):
    """Per-piece lift of a piece laid in course k (OP085 O4 course chunks): lever k x lever_ph; stair (last metre
    levered) lever_ph x stair_lever_last_m / course_height_m for k >= 1, 0 for the ground course. Weighted by the
    course mass shares they sum to the per-piece rules of the derived values."""
    st = p["stages"]
    w = d["course_mass_shares"]
    k = np.arange(len(w), dtype=float)
    if rule == "lever":
        return k * st["lever_ph_per_block_course"]
    r = st["lever_ph_per_block_course"] * st["stair_lever_last_m"] / st["geometry"]["course_height_m"]
    return np.where(k >= 1, r, 0.0)


def tower_pieces(p, d, face, masses, party):
    """Split the tower's blocks for this face and work party. Returns (piece masses, cuts)."""
    if face["mode"] == "sea":
        pull = d["pull_kg_per_person_short"]  # land legs at mu_short (sea_face_crews)
        k = split_counts(masses, pull, party, p["sea"]["payload_kg"])
    else:
        pull = pull_for_mu(p, face["mu"])
        k = split_counts(masses, pull, party)
    pieces = np.repeat(masses / k, k)
    return pieces, int(np.sum(k - 1))


def transport_mh(p, d, face, pieces, relay_idx):
    """Transport man-hours of a tower's pieces. relay_idx 0 = no relay, i>0 = relay_fractions[i-1].
    Returns (leg1 MH, leg2 MH, hoist MH); without relay leg1 = 0 and leg2 = the whole haul."""
    if face["mode"] == "sea":
        mh, hoist = sea_transport_mh(p, d, face, pieces)
        return 0.0, mh, hoist
    crew_sum = float(np.sum(crews(pieces, pull_for_mu(p, face["mu"]))))
    if relay_idx == 0:  # ADD-4 L3: + loading per tonne (half on each relay leg)
        return 0.0, crew_sum * trip_h_land(p, face["C"], face["L"]) + load_mh(p, pieces), 0.0
    f = p["cooperation"]["relay_fractions"][relay_idx - 1]
    c1, l1, c2, l2 = face["legs"][f]
    return (crew_sum * trip_h_leg(p, c1, l1) + load_mh(p, pieces, 0.5),
            crew_sum * trip_h_leg(p, c2, l2) + load_mh(p, pieces, 0.5), 0.0)


# --------------------------------------------------------------------------- cooperation
def accept_prob(p, trust, backlog_days, dist_km):
    c = p["cooperation"]
    if c.get("accept_fixed") is not None:
        return float(c["accept_fixed"])
    z = c["beta0"] + c["beta1"] * trust - c["beta2"] * backlog_days - c["beta3"] * dist_km
    # BUGFIX B001: math.exp overflows for -z > ~709.78 (e.g. a helper backlog > ~14,000 days),
    # which crashed seed 65. The limit of the logistic there is 0.0 (IEEE: 1/(1+inf) = 0.0).
    # Every other value keeps the original expression, so outputs are bit-identical where no overflow occurred.
    if -z > 709.0:
        return 0.0
    return 1.0 / (1.0 + math.exp(-z))


def trust_after(p, trust, helped: bool, refused_after_help: bool):
    c = p["cooperation"]
    if helped:
        trust = trust + c["delta_up"]
    elif refused_after_help:
        trust = trust - c["delta_down"]
    return min(1.0, max(0.0, trust))


def is_alliance(p, t_ab, t_ba):
    thr = p["cooperation"]["alliance_threshold"]
    return t_ab >= thr and t_ba >= thr


def q_update(p, q, reward):
    return q + p["cooperation"]["alpha"] * (reward - q)


def eps_greedy_tb(q, u_eps, u_pick, epsilon):
    """SCENARIOS.md 4.1 (tower base): explore (u_eps < epsilon) = uniform index floor(u_pick n); else argmax Q
    with a random tie-break: the floor(u_pick m)-th of the m tied maxima (index order). Two draws per dimension."""
    n = len(q)
    if u_eps < epsilon:
        return min(n - 1, int(u_pick * n))
    ties = np.flatnonzero(q == np.max(q))
    return int(ties[min(len(ties) - 1, int(u_pick * len(ties)))])


def eps_greedy(q, u_eps, r_idx, epsilon):
    """Epsilon-greedy on one action dimension: explore (uniform index r_idx) if u_eps < epsilon,
    else the greedy action (ties -> lowest index)."""
    if u_eps < epsilon:
        return int(r_idx)
    return int(np.argmax(q))


def cohorts(seed, p, n):
    """Cohort index per site (site order = canonical input order)."""
    order = phase_stream(seed, p).permutation(n)
    k_n = int(round(1.0 / p["time"]["phase_frac"]))
    coh = np.empty(n, dtype=np.int64)
    for k in range(k_n):
        coh[order[(k * n) // k_n:((k + 1) * n) // k_n]] = k
    return coh
