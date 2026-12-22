"""Wave 3 (D049): the engine-A mechanisms of data/inputs/runs/SCENARIOS.md sections 8-18.

Switches (`switch.<name>` dicts, `stages.lift_override`, `ramp.*`) and their constants (scenarios/wave3_constants.yaml,
merged only when a scenario uses them). With no wave-3 key set nothing here is called, so the headline is
byte-identical (identity check, D049). MODEL_CHOICES C53-C78 record every reading of the spec.

Structure:
- pure rules (volumes, ramps, graded lift, carts, food, start rules, build-order units, emulation);
- W3Static: per-run inputs read from data/inputs/extra/ (never derived): food tables, contrast-stone distances,
  wet-ground rasters (read at the route moves of scripts/prep_routes.py), mason regions;
- W3Site: per-site, per-seed switch state attached to a Community (agent.w3);
- build_tasks / execute_season / run_tasks variants used only when agent.w3 is set;
- World-level state: levy budgets, master masons (one process, D039).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import mechanisms as mech

EPS = 1e-12
PAUSED = 3  # staged complexes (10.1): keep built, additions not yet started
ROOT = Path(__file__).resolve().parent.parent


# =========================================================================== switches
def switches(p):
    return p.get("switch") or {}


def active(p):
    """Any wave-3 key in the resolved parameters (switch.*, stages.lift_override)."""
    return bool(p.get("switch")) or p["stages"].get("lift_override") is not None


def sw(p, name):
    return switches(p).get(name)


# =========================================================================== geometry and stage rules
def frustum_vol(geom, z1, z2):
    H = float(geom["tower_height_m"])
    R = float(geom["base_diam_m"]) / 2.0
    r = float(geom["top_diam_m"]) / 2.0
    a = R - (R - r) * z1 / H
    b = R - (R - r) * z2 / H
    return math.pi * (z2 - z1) / 3.0 * (a * a + a * b + b * b)


def mudbrick_share(geom, h):
    """14.9: sb = cone volume of the top h m / cone volume."""
    H = float(geom["tower_height_m"])
    return frustum_vol(geom, max(0.0, H - h), H) / frustum_vol(geom, 0.0, H)


def earth_cost_ph_m3(p):
    """14.3: (dig 4.2 + rho/1000 + rho/50 x 50 x 0.000444) x 2 (build and remove)."""
    r = p["ramp"]
    rho = float(r["earth_density_kg_m3"])
    return (float(r["dig_ph_m3"]) + rho / float(r["compaction_kg_per_ph"])
            + rho / float(r["carry_load_kg"]) * float(r["carry_m"]) * float(r["carry_h_per_m"])) \
        * float(r["build_remove_factor"])


def ramp_volume(spec):
    """14.3: spiral L = h/s, V = s L^2 (w0/2 + (w1 - w0)/3); straight V = 0.5 (h/s) h W."""
    h, s = float(spec["h_m"]), float(spec["slope"])
    if spec["kind"] == "spiral":
        L = h / s
        w0, w1 = float(spec["width0_m"]), float(spec["width1_m"])
        return s * L * L * (w0 / 2.0 + (w1 - w0) / 3.0)
    if spec["kind"] == "straight":
        return 0.5 * (h / s) * h * float(spec["width_m"])
    raise ValueError(f"switch.lift_ramp kind {spec['kind']!r}")


def stair_ph_per_piece_course(p):
    """lever_ph_per_block_course x stair_lever_last_m / course_height_m: lever work of the last metre per course (stair rule)."""
    st = p["stages"]
    return st["lever_ph_per_block_course"] * st["stair_lever_last_m"] / st["geometry"]["course_height_m"]


def share_above(p, d, h):
    """Course weights of the courses whose bed lies at or above h (14.3)."""
    ch = float(p["stages"]["geometry"]["course_height_m"])
    w = d["course_mass_shares"]
    k = np.arange(len(w))
    return float(np.sum(w[k * ch >= h - 1e-9]))


def graded_lift(p, d, pieces, rule, mode, ref):
    """14.2: course = min(15, searchsorted(cw, (cumsum - own)/total, right)), pieces in draw order (rate) or heaviest
    first (order); lever: sum (m/ref) course lever; stair: sum over course >= 1 of (m/ref) lever (last m / course height)."""
    if len(pieces) == 0:
        return 0.0
    m = np.asarray(pieces, dtype=float)
    if mode == "order":
        m = -np.sort(-m, kind="stable")
    elif mode != "rate":
        raise ValueError(f"switch.lift_graded mode {mode!r}")
    w = d["course_mass_shares"]
    cw = np.cumsum(w)
    frac = (np.cumsum(m) - m) / float(m.sum())
    course = np.minimum(len(w) - 1, np.searchsorted(cw, frac, side="right"))
    lev = float(p["stages"]["lever_ph_per_block_course"])
    if rule == "lever":
        return float(np.sum(m / ref * course * lev))
    return float(np.sum((m / ref)[course >= 1])) * stair_ph_per_piece_course(p)


def cart_mh(c, tonnes, L, whole, floor_m):
    """14.12: ceil(t/5) x 6 x (L/0.46389 + L/0.69444)/3600 + t x 1.2 x (1 whole, 0.5 leg); whole trips >= the minimum
    haul (floor_m = transport.min_haul_flatm, ADD-2)."""
    Lx = max(L, floor_m) if whole else L
    return (math.ceil(tonnes / float(c["payload_t"]) - 1e-12) * float(c["men_per_wagon"])
            * (Lx / float(c["loaded_ms"]) + Lx / float(c["empty_ms"])) / 3600.0
            + tonnes * float(c["load_ph_per_t"]) * (1.0 if whole else 0.5))


def food_production(row, f):
    """Food cap (section 11): P = sum_c ha_c arable_c cropped yield + sum_{c != water} ha_c (1 - arable_c) pasture."""
    ar = f["arable_share"]
    P = 0.0
    for c, a in ar.items():
        ha = float(row[f"ha_{c}"])
        P += ha * float(a) * float(f["cropped_share"]) * float(f["net_yield_kg_ha"])
        if c != "water":
            P += ha * (1.0 - float(a)) * float(f["pasture_kg_ha"])
    return P


def food_cap(P, f, season_days):
    """Food cap (section 11): cap = max(min_hands, floor(surplus_share P / (ration_kg season_days)))."""
    return max(int(f["min_hands"]), int(math.floor(float(f["surplus_share"]) * P
                                                   / (float(f["ration_kg"]) * season_days) + 1e-12)))


def demog_target(n, r, T, t):
    """9: target = N if t >= T, else min(N, floor(N exp(r (t - T)) + 1e-9))."""
    if t >= T:
        return n
    return min(n, int(math.floor(n * math.exp(r * (t - T)) + 1e-9)))


# =========================================================================== build order (section 10)
def cohort_sizes(n, k_n=10):
    return [((k + 1) * n) // k_n - (k * n) // k_n for k in range(k_n)]


def order_units(seed, p, towers, types):
    """10.1 / 10.2 / 10.3: returns (cohorts: list of lists of (site idx, tower limit)), staged flags or None.
    A unit (i, hi) means: site i builds up to tower index hi (exclusive); hi = None means the whole site."""
    po = sw(p, "phase_order")
    n = len(towers)
    k_n = int(round(1.0 / p["time"]["phase_frac"]))
    base = np.random.default_rng([seed, int(p["time"]["phase_stream"])]).permutation(n)
    rule = po["rule"]
    staged = None
    if rule == "staged":
        s = float(po["staged_share"])
        u = np.random.default_rng([seed, int(p["time"]["phase_stream"]), 10]).random(n)
        staged = (np.asarray(towers) >= 2) & (u < s)
        units = [(int(i), 1 if staged[i] else None) for i in base]
        add = np.random.default_rng([seed, int(p["time"]["phase_stream"]), 11]).permutation(n)
        units += [(int(i), None) for i in add if staged[i]]
    elif rule == "types_first":
        sel = set(po["types"])
        units = [(int(i), None) for i in base if types[i] in sel] + [(int(i), None) for i in base if types[i] not in sel]
    elif rule == "emulation":
        return None, None  # emulation_cohorts (needs coordinates)
    else:
        raise ValueError(f"switch.phase_order rule {rule!r}")
    m = len(units)
    cohorts = []
    for j in range(k_n):
        sl = units[(j * m) // k_n:((j + 1) * m) // k_n]
        merged = {}
        for i, hi in sl:  # two units of one site in one slice merge (whole site)
            merged[i] = None if i in merged else hi
        cohorts.append([(i, merged[i]) for i in dict.fromkeys(i for i, _ in sl)])
    return cohorts, staged


def emulation_cohorts(seed, p, xy, towers):
    """10.3: cohort sizes as the headline; cohort 1 = the headline's first cohort; each later cohort drawn without
    replacement with p = w / sum w, w_i = 1 + k T_i, T_i = sum over sites within R of TWR_N x built flag, from
    default_rng([seed, phase_stream, 20]). Built = sites of earlier cohorts (the whole order is fixed at set-up)."""
    from scipy.spatial import cKDTree
    po = sw(p, "phase_order")
    k, R = float(po["strength"]), float(po["R_m"])
    n = len(towers)
    k_n = int(round(1.0 / p["time"]["phase_frac"]))
    ps = int(p["time"]["phase_stream"])
    base = np.random.default_rng([seed, ps]).permutation(n)
    sizes = cohort_sizes(n, k_n)
    tree = cKDTree(np.asarray(xy, dtype=float))
    pairs = tree.query_pairs(R, output_type="ndarray")
    xy = np.asarray(xy, dtype=float)
    if len(pairs):
        dd = np.hypot(*(xy[pairs[:, 0]] - xy[pairs[:, 1]]).T)
        pairs = pairs[dd <= R]
    tw = np.asarray(towers, dtype=float)
    built = np.zeros(n, dtype=bool)
    first = base[:sizes[0]]
    built[first] = True
    cohorts = [[(int(i), None) for i in first]]
    rng = np.random.default_rng([seed, ps, 20])
    a, b = (pairs[:, 0], pairs[:, 1]) if len(pairs) else (np.zeros(0, int), np.zeros(0, int))
    for j in range(1, k_n):
        T = np.zeros(n)
        np.add.at(T, a, tw[b] * built[b])
        np.add.at(T, b, tw[a] * built[a])
        unb = np.flatnonzero(~built)
        w = 1.0 + k * T[unb]
        pick = rng.choice(unb, sizes[j], replace=False, p=w / w.sum()) if sizes[j] else np.zeros(0, int)
        built[pick] = True
        cohorts.append([(int(i), None) for i in pick])
    return cohorts


# =========================================================================== per-run inputs (data/inputs/extra/)
class W3Static:
    """Per-run inputs of the switches, read once (run.py) and shared by every seed's model."""

    def __init__(self, p, sites, faces=None, paths=None, root=ROOT, read=True):
        """read=False: no input file is read (tests set food_cap / surplus_t / bichrome / region / wet_share)."""
        self.p = p
        self.root = Path(root)
        S = switches(p)
        C = p.get("w3const") or {}
        self.uids = sites["UID"].tolist()
        self.n = len(self.uids)
        self.hashes = {}
        self.food_P = None
        self.food_cap = None
        self.surplus_t = None
        self.bichrome = None
        self.region = None
        self.wet_share = None
        if not read:
            return
        f = S.get("food_cap")
        if f is not None:
            self.food_P = self._food(f, C)
            sd = float(p["time"]["season_days"])
            self.food_cap = np.array([food_cap(P, f, sd) for P in self.food_P], dtype=np.int64)
        f = S.get("feast_attract")
        if f is not None:
            P = self._food(f, C)
            self.surplus_t = np.array([float(f["surplus_share"]) * x / 1000.0 for x in P])
        if S.get("bichrome") is not None:
            path = self.root / C["bichrome_inputs"]
            df = self._by_uid(pd.read_csv(path), path)
            self.bichrome = (df["dist_basalt_m"].to_numpy(float), df["dist_limestone_m"].to_numpy(float))
        ms = S.get("masons")
        if ms is not None and ms.get("regions") is not None:
            fn, col = C["mason_regions"][ms["regions"]]
            path = self.root / fn
            self.region = self._by_uid(pd.read_csv(path), path)[col].to_numpy(np.int64)
        if faces is not None and paths is not None:
            hp = S.get("haul_profile") or {}
            need03 = any((hp.get(r) or {}).get("moves") == "c03" for r in ("short", "long"))
            if need03 or hp.get("wet") is not None:
                self._routes(p, faces, paths, need03, hp.get("wet"), C)

    def _by_uid(self, df, path):
        df = df.set_index("UID")
        missing = set(self.uids) - set(df.index)
        if missing:
            raise ValueError(f"{path}: {len(missing)} sites missing")
        self.hashes[f"w3:{Path(path).name}"] = mech_sha(path)
        return df.loc[self.uids]

    def _food(self, f, C):
        fn = str(f["catchment_file"])
        path = self.root / C["food_dir"] / Path(fn).name  # 'food/site_food_r1500.csv' -> data/inputs/extra/...
        df = self._by_uid(pd.read_csv(path), path)
        return [food_production(r, f) for r in df.to_dict("records")]

    def _routes(self, p, faces, paths, need03, wet, C):
        """16.1: mu-0.3 legs (moves:c03) and wet-profile costs from the route moves of scripts/prep_routes.py; wet
        move costs READ from the provided raster at each move (band = move direction), never derived."""
        from . import towerbase as mtb
        fp = paths["site_faces"]
        rec = mtb.check_routes(p, fp)
        js, npz, idxp = mtb.routes_paths(fp)
        z = np.load(npz)
        self.hashes["w3:site_routes_npz"] = mech_sha(npz)
        ridx = pd.read_parquet(idxp)
        rmap = {(u, int(f)): (int(a), int(n)) for u, f, a, n in zip(ridx["UID"], ridx["face_id"], ridx["ptr0"],
                                                                   ridx["n_moves"])}
        c03, ln = z["c03"].astype(np.int64), z["len"]
        cw = None
        if wet is not None:
            import rasterio
            path = self.root / C["wet_moves"][wet["moves"]]
            self.hashes[f"w3:{path.name}"] = mech_sha(path)
            cell, dr = z["cell"].astype(np.int64), z["dir"].astype(np.int64)
            cw = read_moves(path, cell, dr, rec["grid"])
            if wet["mode"] == "route_share":
                bit = int(C["wet_class_bits"][wet["key"]])
                cpath = self.root / C["wet_classes"]
                self.hashes[f"w3:{cpath.name}"] = mech_sha(cpath)
                with rasterio.open(cpath) as r:
                    cls = r.read(1)
                    W = r.width
                inkey = (cls[cell // W, cell % W] & bit) > 0
                del cls
                spath = self.root / C["wet_site_csv"]
                site = self._by_uid(pd.read_csv(spath), spath)[wet["key"]].to_numpy(float)
                self.wet_share = np.zeros(self.n)
            del cell, dr
        fr = p["cooperation"]["relay_fractions"]
        for i, u in enumerate(self.uids):
            for f in faces[u]:
                if f["mode"] != "land":
                    continue
                r = rmap.get((u, int(f["face_id"])))
                if r is None:
                    zero = {x: (0.0, 0.0, 0.0, 0.0) for x in fr}
                    if need03:
                        f["legs03"] = zero
                    if cw is not None:
                        f["C_wet"], f["legs_wet"] = 0.0, zero
                    continue
                a, n = r
                legs = mtb._legs(p, c03[a:a + n], ln[a:a + n], int(f["C03"]), float(f["L"]))
                if need03:
                    f["legs03"] = {x: v[:4] for x, v in legs.items()}
                if cw is not None:
                    seg = cw[a:a + n]
                    cb = np.concatenate(([0], np.cumsum(seg)))
                    Cw = float(cb[-1])
                    f["C_wet"] = Cw
                    f["legs_wet"] = {x: (float(cb[v[4]]), v[1], Cw - float(cb[v[4]]), v[3]) for x, v in legs.items()}
            if cw is not None and wet["mode"] == "route_share":
                f0 = next((f for f in faces[u] if f["mode"] == "land"), None)
                r = rmap.get((u, int(f0["face_id"]))) if f0 is not None else None
                if r is None or r[1] == 0:
                    self.wet_share[i] = site[i]  # 16.1: the site cell's class when the site has no route
                else:
                    a, n = r
                    L = ln[a:a + n]
                    self.wet_share[i] = float(np.sum(L * inkey[a:a + n]) / np.sum(L))


def read_moves(path, cell, dr, grid=None):
    """Move costs READ from an 8-band drag-cost raster at route moves (16.1): a move is stored at its departing cell
    with its direction k (1..8 = N, NE, ..., NW, as scripts/prep_routes.py); its cost is band k at that cell. Read
    band by band (one band in memory at a time)."""
    import rasterio
    out = np.zeros(len(cell), dtype=np.int64)
    with rasterio.open(path) as r:
        if grid is not None and [r.height, r.width] != list(grid):
            raise ValueError(f"{path}: grid {r.height}x{r.width} != routes grid {grid}")
        W = r.width
        rows, cols = cell // W, cell % W
        for k in range(1, 9):
            sel = np.flatnonzero(dr == k)
            if len(sel):
                band = r.read(k)
                out[sel] = band[rows[sel], cols[sel]]
                del band
    return out


def mech_sha(path):
    from .params import sha256_file
    return sha256_file(path)


# =========================================================================== per-site state
class W3Site:
    """Switch state of one community for one seed (attached as agent.w3)."""
    __slots__ = ("vf", "hf", "units", "unit_blk", "clear_left", "surplus_t", "food_cap", "bich", "wet_f",
                 "region", "lintel_waits", "repairs", "mh_repair", "tower_mh", "mh_levy", "mh_master",
                 "tcharged", "mh_repair_done",
                 "mason_need", "master", "vf_blocks", "feast")

    def __init__(self):
        self.vf, self.hf, self.vf_blocks = 1.0, 1.0, 1.0
        self.units = []
        self.unit_blk = {}
        self.clear_left = None
        self.surplus_t = 0.0
        self.food_cap = None
        self.bich = None
        self.wet_f = None
        self.region = 0
        self.lintel_waits = 0
        self.repairs = []  # OP282: open repair tasks (Repair), in creation order
        self.mh_repair = 0.0  # R5: MH of every repair task assigned (SCENARIOS.md 13 'It is recorded in mh_repair')
        self.mh_repair_done = 0.0  # the part of it worked by the island's end
        self.tower_mh = []  # finished real towers (indices)
        self.tcharged = {}  # O27: charged MH per tower index
        self.mh_levy = 0.0
        self.mh_master = 0.0
        self.mason_need = False
        self.master = None
        self.feast = None

    @property
    def repair_h(self):
        """MH of repair work still open (all open repair tasks)."""
        return sum(r.amt for r in self.repairs)


class Repair:
    """13 / OP282: one build-stage repair task ("one build-stage repair task of repair_frac x ... x n" per draw with
    n > 0): no help (never asked, no parts), worked by the community's own hands at factor 1, in its pool in
    chain-stage order (build, key 4) then creation order (World.next_seq at the draw). `amt` = MH left."""
    __slots__ = ("amt", "seq")
    stage = "build"

    def __init__(self, amt, seq):
        self.amt, self.seq = float(amt), seq

    def key(self):
        return (4, self.seq)  # helptime.STAGE_KEY["build"]


def unit_volumes(p, seed, uidn, towers):
    """12: extra masonry units of a site, in the order wall, village, rifascio; k = position among the site's units."""
    S = switches(p)
    out = []
    eu = S.get("extra_units") or {}
    w = eu.get("wall")
    if w is not None and towers >= int(w["min_towers"]):
        per = w["perimeter_by_towers"]
        m3 = float(per[min(towers, len(per)) - 1]) * float(w["height_m"]) * float(w["thickness_m"]) * float(w["fill"])
        out.append({"kind": "wall", "m3": m3, "height": float(w["height_m"])})
    v = eu.get("village")
    if v is not None and towers >= int(v["min_towers"]):
        huts = v["huts_by_towers"]
        nh = float(huts[min(towers, len(huts)) - 1])
        m3 = nh * math.pi * (float(v["hut_diam_m"]) + float(v["wall_thick_m"])) * float(v["wall_height_m"]) \
            * float(v["wall_thick_m"]) * float(v["fill"])
        if m3 > 0:
            out.append({"kind": "village", "m3": m3, "height": float(v["wall_height_m"])})
    r = S.get("rifascio")
    if r is not None and towers >= int(r["min_towers"]):
        if np.random.default_rng([seed, uidn, 1306]).random() < float(r["share"]):
            m3 = float(r["perimeter_m"]) * float(r["height_m"]) * float(r["thickness_m"]) * float(r["fill"])
            out.append({"kind": "rifascio", "m3": m3, "height": float(r["height_m"])})
    for k, u in enumerate(out):
        u["k"] = k
        u["tonnes"] = u["m3"] * p["stone"]["webster_density_kg_m3"] / 1000.0
    return out


def setup_sites(model, static):
    """Per-seed switch state of every local community (Model.__init__)."""
    p, seed = model.p, model.seed
    S = switches(p)
    sites = model.sites
    towers = sites["TWR_N"].to_numpy()
    types = sites["TYPE"].tolist()
    xs, ys = sites["x"].to_numpy(float), sites["y"].to_numpy(float)
    geom = p["stages"]["geometry"]
    fill = S.get("fill")
    mud = S.get("mudbrick")
    sb = mudbrick_share(geom, float(mud["h_m"])) if mud is not None else 0.0
    tc = S.get("type_cost") or {}
    sd = S.get("size_draw")
    clr = S.get("clearance")
    n_i = None
    if clr is not None:
        from scipy.spatial import cKDTree
        tree = cKDTree(np.c_[xs, ys])
        R = float(clr["R_m"])
        n_i = np.array([len(x) for x in tree.query_ball_point(np.c_[xs, ys], R)])
        budget0 = float(clr["Y_t_ha"]) * math.pi * R * R / 1e4
    for i, a in model.agents.items():
        w = W3Site()
        t = int(towers[i])
        if types[i] in tc:
            w.vf, w.hf = float(tc[types[i]]["volume"]), float(tc[types[i]]["height"])
        if sd is not None and t == 1:
            sh = np.asarray(sd["floor_shares"], dtype=float)
            k = int(np.random.default_rng([seed, a.uidn, 2501]).choice(3, p=sh / sh.sum()))
            w.vf, w.hf = w.vf * float(sd["volume"][k]), w.hf * float(sd["height"][k])
        w.vf_blocks = w.vf * ((1.0 - float(fill["f"])) if fill is not None else 1.0) * (1.0 - sb)
        w.units = unit_volumes(p, seed, a.uidn, t)
        if n_i is not None:
            w.clear_left = budget0 / n_i[i]
        if static.food_cap is not None:
            w.food_cap = int(static.food_cap[i])
        if static.surplus_t is not None:
            w.surplus_t = float(static.surplus_t[i])
            w.feast = float(S["feast_attract"]["beta4"])
        if static.bichrome is not None:
            w.bich = (float(static.bichrome[0][i]), float(static.bichrome[1][i]))
        if static.wet_share is not None:
            w.wet_f = float(static.wet_share[i])
        if static.region is not None:
            w.region = int(static.region[i])
        a.w3 = w
        a.vf_blocks = w.vf_blocks
        a.n_build = a.towers + len(w.units)
        a.tower_limit = a.n_build
        if w.food_cap is not None:
            a.food_hands_cap = w.food_cap
        if model.world.masons is not None:
            w.mason_need = bool(model.world.masons.need[i])


# =========================================================================== stage hours of one tower / unit
def dress_parts(p, d, towers, cls):
    """(Webster part, facade part) of the dressing per tower, before hardness (headline rule + 16.3)."""
    st = p["stages"]
    sr = sw(p, "stage_rates") or {}
    if towers <= st["dress_none_max_towers"]:
        return 0.0, 0.0
    web = d["dress_ph_per_tower_webster"]
    if sr.get("webster_dress_hours") is not None:  # 16.3: Webster dressing at 5 h instead of 8
        web = st["webster_md_per_tower_dress"] * float(sr["webster_dress_hours"])
    fac = 0.0
    if towers >= st["dress_fine_min_towers"] and towers >= st["fine_min_towers"]:
        fac = d["facade_extra_ph_per_tower"]
        if sr.get("facade_dress_ph_m3") is not None:  # 16.3: facing m3 x rate replaces the facade extra
            from .derived import outer_cone_face_m2
            fac = outer_cone_face_m2(st["geometry"]) * st["facing_thickness_m"] * float(sr["facade_dress_ph_m3"])
    return web, fac


def quarry_ph(p, d, face):
    """Headline quarry rule + 16.3 quarry_ph_m3.joints_low (sites on the joints rule only)."""
    st = p["stages"]
    sr = sw(p, "stage_rates") or {}
    rule = mech.quarry_technique(p, face["on_outcrop"])  # ADD-4 L2: bedrock everywhere unless the row sets its rule
    jl = (sr.get("quarry_ph_m3") or {}).get("joints_low")
    if rule == "joints_low" and jl is not None:
        return float(jl) * d["stone_m3_per_tower"] * mech.hardness(p, face["cls"])
    return mech.quarry_base_ph(p, d, face["on_outcrop"], face["cls"])


def build_ph(p, d):
    sr = sw(p, "stage_rates") or {}
    if sr.get("build_ph_m3") is not None:  # 16.3: walling without lift = rate x vol
        return float(sr["build_ph_m3"]) * d["stone_m3_per_tower"]
    return mech.build_base_ph(d)


def lift_ph(a, pieces):
    """Lift of one real tower: 14.4 override, 14.3 ramps (stair sites), 14.2 graded, else the headline per-piece rule;
    x the height factor (10.2 / 14.13)."""
    p, d = a.p, a.d
    S = switches(p)
    rule = p["stages"].get("lift_override") or mech.lift_rule(p, a.site_type)
    n = len(pieces)
    if rule == "ramp":  # 14.4: one straight ramp to the full tower height, slope 0.2, width 3.0
        H = float(p["stages"]["geometry"]["tower_height_m"])
        V = ramp_volume({"kind": "straight", "h_m": H, "slope": p["ramp"]["override_slope"],
                         "width_m": p["ramp"]["override_width_m"]})
        lift = V * earth_cost_ph_m3(p)
    elif S.get("lift_ramp") is not None and rule == "stair":
        spec = S["lift_ramp"]
        lift = ramp_volume(spec) * earth_cost_ph_m3(p) \
            + n * share_above(p, d, float(spec["h_m"])) * stair_ph_per_piece_course(p)
    elif S.get("lift_graded") is not None:
        g = S["lift_graded"]
        ref = float(g.get("lift_ref_kg", p["w3const"]["lift_ref_kg"]))
        lift = graded_lift(p, d, pieces, rule, g["mode"], ref)
    else:
        lift = n * (d["lift_ph_per_piece_lever"] if rule == "lever" else d["lift_ph_per_piece_stair"])
    return lift * a.w3.hf


# =========================================================================== transport
def _seg(p, crew_sum, C, L, whole, speed, load_rate, tonnes):
    """Leg MH = crews x trip(C, L, part, speed, load) (16.1); load_ph_per_t replaces the load time by tonnes x rate
    (whole) or half of it (relay leg). ADD-4 L3: without a profile rate, the addendum's per-tonne loading is added
    (load_unload_h is 0 where L3 applies)."""
    tr = p["transport"]
    if whole:
        mh = tr["min_haul_flatm"]
        Cx, Lx, part = max(C, mh), max(L, mh), 1.0
    else:
        Cx, Lx, part = C, L, 0.5
    base = Cx / speed / 3600.0 + Lx / tr["return_walk_ms"] / 3600.0
    if load_rate is None:
        return crew_sum * (base + mech.load_unload_h(p) * part) + tonnes * mech.load_rate(p) * part
    return crew_sum * base + tonnes * float(load_rate) * part


def split_pull(a, face):
    """Pull that sizes the block splits: 16.1 pull_kg of the site's rule (O1: the face carries the site's rails flag);
    the wet profile in mode all; else f/mu. Sea faces: the sea rule's land-leg pull f/mu_short (PARAMETERS.md 141);
    haul profiles are rules of land routes (SCENARIOS.md 16.1 'short is the dry-ground rule'), O32."""
    p = a.p
    hp = sw(p, "haul_profile") or {}
    if face["mode"] == "sea":
        return a.d["pull_kg_per_person_short"]
    prof = hp.get("long" if face["rails"] else "short") or {}
    if prof.get("pull_kg") is not None:
        return float(prof["pull_kg"])
    wet = hp.get("wet")
    if wet is not None and not face["rails"] and wet["mode"] == "all":
        return p["transport"]["f_person_kgf"] / float(wet["mu"])
    return mech.pull_for_mu(p, face["mu"])


def tower_pieces(a, face, masses):
    p = a.p
    pull = split_pull(a, face)
    if face["mode"] == "sea":
        k = mech.split_counts(masses, pull, a.builders, p["sea"]["payload_kg"])
    else:
        k = mech.split_counts(masses, pull, a.builders)
    return np.repeat(masses / k, k), int(np.sum(k - 1))


def land_haul(a, face, pieces, ri, tonnes):
    """(leg1, leg2) MH of a land face under 14.12 carts, 16.2 carry, 16.1 haul profiles (pull, moves, speed, load,
    wet, walk); otherwise the headline rule (mech.transport_mh)."""
    p, d = a.p, a.d
    S = switches(p)
    C3 = p["w3const"]
    carts = S.get("carts")
    if carts is not None and face["rails"] and a.towers >= int(carts["min_towers"]):
        if ri == 0:
            return 0.0, cart_mh(carts, tonnes, face["L"], True, p["transport"]["min_haul_flatm"])  # ADD-2
        f = p["cooperation"]["relay_fractions"][ri - 1]
        c1, l1, c2, l2 = face["legs"][f]
        return cart_mh(carts, tonnes, l1, False, 0.0), cart_mh(carts, tonnes, l2, False, 0.0)
    ca = S.get("carry")
    if ca is not None and ri == 0 and face["L"] <= float(ca["max_m"]):
        return 0.0, tonnes * float(ca["ph_per_t"])
    hp = S.get("haul_profile")
    if hp is None:
        l1, l2, _h = mech.transport_mh(p, d, face, pieces, ri)
        return l1, l2
    rule = "long" if face["rails"] else "short"
    prof = hp.get(rule) or {}
    tr = p["transport"]
    pull = float(prof["pull_kg"]) if prof.get("pull_kg") is not None else mech.pull_for_mu(p, face["mu"])
    speed = float(prof.get("speed_ms") or tr["drag_speed_ms"])
    load = prof.get("load_ph_per_t")
    if prof.get("moves") == "c03":
        C, legs = face["C03"], face["legs03"]
    elif prof.get("moves") is None:
        C, legs = face["C"], face["legs"]
    else:
        raise ValueError(f"haul profile moves {prof['moves']!r} for rule {rule}")
    crew = mech.crews(pieces, pull)
    cs = float(np.sum(crew))
    walk = hp.get("walk")

    def seg(Cx, Lx, whole):
        mh = _seg(p, cs, Cx, Lx, whole, speed, load, tonnes)
        if walk is not None:  # 16.1 walked blocks: per piece min(sledge crew x sledge trip, cw x walking trip)
            m = np.asarray(pieces)
            cw = np.maximum(float(walk["min_crew"]), np.ceil(m / float(walk["kg_per_person"])))
            ok = (m >= float(walk["min_kg"])) & (cw <= a.builders)
            if ok.any():
                # ADD-8 A3: without a profile load rate, the ADD-4 L3 per-tonne loading is booked once for the
                # tower's tonnes (half on a relay leg) whether the pieces are walked or sledged; the per-piece
                # min() compares the trips without it. Rows with their own load rate keep the per-piece trip.
                sl = crew * _seg(p, 1.0, Cx, Lx, whole, speed, None, 0.0) if load is None else \
                    np.array([_seg(p, c, Cx, Lx, whole, speed, load, x / 1000.0) for c, x in zip(crew, m)])
                # O24 (SCENARIOS.md 16.1 'Leg MH = crews x trip(C, L, part, speed, load)'): the walking trip is the
                # trip rule with the walking speed on the flat-metre cost C, the walk back on L, load_h (half on a
                # leg); whole trips use at least min_haul_flatm in both terms
                if whole:
                    mh0 = float(tr["min_haul_flatm"])  # ADD-2: the minimum haul parameter
                    Cw, Lw = max(Cx, mh0), max(Lx, mh0)
                    wt = Cw / float(walk["speed_ms"]) / 3600.0 + Lw / tr["return_walk_ms"] / 3600.0 \
                        + float(walk["load_h"])
                else:
                    wt = Cx / float(walk["speed_ms"]) / 3600.0 + Lx / tr["return_walk_ms"] / 3600.0 \
                        + float(walk["load_h"]) / 2.0
                mh = float(np.sum(np.where(ok, np.minimum(sl, cw * wt), sl)))
                if load is None:
                    mh += tonnes * mech.load_rate(p) * (1.0 if whole else 0.5)
        return mh

    def wet_seg(Cx, Lx, whole):
        wpull = tr["f_person_kgf"] / float(hp["wet"]["mu"])
        return _seg(p, float(np.sum(mech.crews(pieces, wpull))), Cx, Lx, whole, speed, load, tonnes)

    wet = hp.get("wet") if not face["rails"] else None
    if ri == 0:
        dry = seg(C, face["L"], True)
        if wet is None:
            return 0.0, dry
        wl = wet_seg(face["C_wet"], face["L"], True)
        f = 1.0 if wet["mode"] == "all" else a.w3.wet_f
        return 0.0, (1.0 - f) * dry + f * wl
    fr = p["cooperation"]["relay_fractions"][ri - 1]
    c1, l1, c2, l2 = legs[fr]
    d1, d2 = seg(c1, l1, False), seg(c2, l2, False)
    if wet is None:
        return d1, d2
    w1, _l1, w2, _l2 = face["legs_wet"][fr]
    f = 1.0 if wet["mode"] == "all" else a.w3.wet_f
    return (1.0 - f) * d1 + f * wet_seg(w1, l1, False), (1.0 - f) * d2 + f * wet_seg(w2, l2, False)


def sea_haul(a, face, pieces):
    """O8: land legs crewed at mu_short, the boat leg at pull_kg_per_person (mech.sea_transport_mh)."""
    mh, hoist = mech.sea_transport_mh(a.p, a.d, face, pieces)
    return 0.0, mh, hoist


def bichrome_mh(a, face, pieces):
    """14.11: (share, contrast haul of all pieces) or (0, 0) when the tower's stone has no contrast pair."""
    p = a.p
    b = sw(p, "bichrome")
    C3 = p["w3const"]
    cls = face["cls"]
    if cls == "basalt":
        dist = a.w3.bich[1]
    elif cls == "limestone/marble":
        dist = a.w3.bich[0]
    else:
        return 0.0, 0.0
    from .derived import outer_cone_face_m2
    phi = min(1.0, outer_cone_face_m2(p["stages"]["geometry"]) * float(C3["bichrome_facing_m"])
              / a.d["stone_m3_per_tower"])
    share = float(b["b"]) * phi
    Lc = max(float(p["transport"]["min_haul_flatm"]), float(C3["bichrome_detour"]) * dist)  # ADD-2
    f0 = a.faces[0]
    lo, hi = C3["bichrome_ratio_clip"]
    ratio = min(hi, max(lo, f0["C"] / f0["L"])) if f0["mode"] == "land" and f0["L"] > 0 else float(lo)
    mu = p["transport"]["mu_long"] if Lc > float(C3["bichrome_rails_m"]) else p["transport"]["mu_short"]
    crew = float(np.sum(mech.crews(pieces, mech.pull_for_mu(p, mu))))
    return share, crew * mech.trip_h_land(p, Lc * ratio, Lc) + mech.load_mh(p, pieces)  # ADD-4 L3


# =========================================================================== tasks
def build_tasks(a, t, fi, ri, for_estimate=False):
    """Headline task chain (O13: SCENARIOS.md 3) with the switches; quarry -> dress -> transport -> [lintel] -> build
    [-> vault]."""
    from .community import Chunk, Task, course_chunks, lift_by_course
    p, d = a.p, a.d
    S = switches(p)
    C3 = p["w3const"]
    w = a.w3
    face = a.faces[fi]
    unit = w.units[t - a.towers] if t >= a.towers else None
    masses = tower_masses(a, t, face)
    pieces, cuts = tower_pieces(a, face, masses)
    n = len(pieces)
    jh = p["cooperation"]["join_hands_per_block"]
    setup, _al = a.face_setup(face, for_estimate)
    if not for_estimate:
        a.face_log.append((int(t), str(face["mode"]), int(face["face_id"]), int(face.get("rank", -1)), int(ri)))
    if unit is not None:  # 12: no within-site learning discount (the cross-site skill still applies)
        fq = 1.0 if for_estimate else mech.skill_factor(p, d, a.skill["quarry"])
        fd = 1.0
        fb = 1.0 if for_estimate else mech.skill_factor(p, d, a.skill["build"])
    else:
        fq = 1.0 if for_estimate else a.factor_owner("quarry")
        fd = 1.0 if for_estimate else a.factor_owner("dress")
        fb = 1.0 if for_estimate else a.factor_owner("build")
    tonnes = float(np.sum(masses)) / 1000.0
    hard = mech.hardness(p, face["cls"])
    vol = d["stone_m3_per_tower"]
    # ---- transport
    if face["mode"] == "sea":
        leg1, leg2, hoist = sea_haul(a, face, pieces)
    else:
        leg1, leg2 = land_haul(a, face, pieces, ri, tonnes)
        hoist = 0.0
    if unit is None:  # ADD-4 L1: the real tower's share of the rail laying of its route (owner, transport)
        hoist += mech.rail_lay_mh(p, face, a.towers)
    extra_tr = []
    if unit is None and S.get("bichrome") is not None:
        share, cmh = bichrome_mh(a, face, pieces)
        if share > 0:
            leg1, leg2, hoist = leg1 * (1 - share), leg2 * (1 - share), hoist * (1 - share)
            extra_tr.append(Chunk("transport", share * cmh))
    s_cl = 0.0
    if unit is None and S.get("clearance") is not None and w.clear_left is not None:
        s_cl = min(1.0, w.clear_left / tonnes) if tonnes > 0 else 0.0
        if not for_estimate:
            w.clear_left = max(0.0, w.clear_left - s_cl * tonnes)
        if s_cl > 0:
            loc = float(np.sum(mech.crews(pieces, d["pull_kg_per_person_short"]))) * mech.trip_h_land(p, 0.0, 0.0) \
                + mech.load_mh(p, pieces)  # ADD-4 L3
            leg1, leg2, hoist = leg1 * (1 - s_cl), leg2 * (1 - s_cl), hoist * (1 - s_cl)
            extra_tr.append(Chunk("transport", s_cl * loc))
    # ---- stage hours
    found = 0.0
    fillcarry = 0.0
    rub_t = 0.0
    if unit is not None:  # 12: quarry = site rate x m3 x hardness, dress 0, build = Webster build x t/tonnes_per_tower + lever
        rate = quarry_ph(p, d, face) / vol
        q = rate * unit["m3"]
        dress = 0.0
        b = d["build_ph_per_tower"] * unit["tonnes"] / float(p["stone"]["tonnes_per_tower"])
        nc = math.ceil(unit["height"] / float(p["stages"]["geometry"]["course_height_m"]) - 1e-9)
        lift = n * float(p["stages"]["lever_ph_per_block_course"]) * (nc - 1) / 2.0
    else:
        q = quarry_ph(p, d, face) * w.vf
        web, fac = dress_parts(p, d, a.towers, face["cls"])
        web, fac = web * hard * w.vf, fac * hard * w.vf
        b = build_ph(p, d) * w.vf
        vd = S.get("vault_dress")
        if vd is not None:  # 14.1: x = v vol 59.5 hard; none-rule sites dress = x, else max(dress, x)
            x = float(vd["v"]) * vol * float(C3["vault_dress_ph_m3"]) * hard
            if web + fac <= 0:
                web, fac = x, 0.0
            elif x > web + fac:
                web, fac = x - fac, fac
        mo = S.get("mortar")
        if mo is not None:  # 14.6
            b += float(mo["m"]) * vol * float(C3["mortar_ph_m3"])
        fl = S.get("fill")
        if fl is not None:  # 14.7
            f = float(fl["f"])
            q = (1 - f) * q + f * vol * float(C3["fill_quarry_ph_m3"])
            b = (1 - f) * b + f * vol * float(C3["fill_build_ph_m3"])
            web = (1 - f) * web
            rub_t = f * float(p["stone"]["tonnes_per_tower"]) * mech.mass_factor(p, face["cls"]) * w.vf
            Lc = face["L"] if face["mode"] == "land" else a.faces[0]["L"]
            fillcarry = rub_t * 1000.0 / float(C3["basket_kg"]) * max(Lc, float(p["transport"]["min_haul_flatm"])) \
                * float(C3["basket_h_per_m"])
        mb = S.get("mudbrick")
        if mb is not None:  # 14.9
            sb = mudbrick_share(p["stages"]["geometry"], float(mb["h_m"]))
            q *= (1 - sb)
            web, fac = web * (1 - sb), fac * (1 - sb)
            b += vol * sb * float(C3["mudbrick_ph_m3"])
        if s_cl > 0:  # 14.8
            q = q * (1 - s_cl) + s_cl * vol * float(C3["clearance_scree_ph_m3"])
        dress = web + fac
        lift = lift_ph(a, pieces)
        fo = S.get("found")
        if fo is not None and t == 0:  # 14.5
            found = float(C3["found_footprint_m2"]) * a.towers * float(fo["depth_m"]) * float(C3["found_ph_m3"])
    qch = [Chunk("setup", setup), Chunk("split", cuts * p["stages"]["split_cost_mh"]),
           Chunk("quarry", q, disc=True, join=True, cap=jh["quarry"] * n)]
    if found > 0:
        qch.append(Chunk("found", found, join=True, cap=jh["quarry"] * n))
    trc = ([Chunk("transport", leg1, join=True, relay=True, amt2=leg2)] if ri > 0
           else [Chunk("transport", leg2)]) + [Chunk("transport", hoist)] + extra_tr
    if fillcarry > 0:
        trc.append(Chunk("fillcarry", fillcarry))
    tasks = [Task("quarry", qch, fq),
             Task("dress", [Chunk("dress", dress, disc=True, join=True, cap=jh["dress"] * n)], fd),
             Task("transport", trc, 1.0)]
    li = S.get("lintel")
    if li is not None and unit is None:  # 14.10: one lintel per real tower, after the haul (O25), before the build
        f0 = a.faces[0]
        if f0["mode"] == "land":
            crew = math.ceil(float(li["kg"]) / mech.pull_for_mu(p, f0["mu"]) - 1e-12)
            mh = crew * mech.trip_h_land(p, f0["C"], f0["L"]) + mech.load_mh(p, [float(li["kg"])])  # ADD-4 L3
        else:  # O33: face 0 by sea: crew at the sea rule's land pull, whole sea trip
            crew = math.ceil(float(li["kg"]) / a.d["pull_kg_per_person_short"] - 1e-12)
            mh = crew * mech.trip_h_sea(p, d, f0["C1"], f0["L1"], f0["C2"], f0["L2"], f0["sea_km"]) \
                + mech.sea_load_mh(p, [float(li["kg"])])  # ADD-4 L3
        lt = Task("lintel", [Chunk("lintel", mh)], 1.0)
        lt.gate = "lintel"
        lt.lintel = (crew, mh)
        lt.blocked = crew > a.builders and not for_estimate
        tasks.append(lt)
    ms = S.get("masons")
    if unit is not None:  # 12: courses of the unit's own height, equal shares (cap per block of a course, O4)
        nc = max(1, math.ceil(unit["height"] / float(p["stages"]["geometry"]["course_height_m"]) - 1e-9))
        cap_u = jh["build"] * n / nc
        bchunks = lambda sc: [Chunk("build", b * sc, disc=True, join=True, cap=cap_u),  # noqa: E731
                              Chunk("lift", lift * sc, join=True, cap=cap_u)]
    else:  # O4: course chunks, hands capped per block of the course being laid
        rule = p["stages"].get("lift_override") or mech.lift_rule(p, a.site_type)
        if rule == "ramp" or S.get("lift_graded") is not None or (S.get("lift_ramp") is not None and rule == "stair"):
            lk = lift_by_course(p, d, rule, n, lift)  # a switch's lift total spread over the courses (C78)
        else:
            lk = lift_by_course(p, d, rule, n) * w.hf  # the headline per-course rule (bit-identical to the headline)
        bchunks = lambda sc: course_chunks(p, d, b, lk, n, sc, merged=for_estimate)  # noqa: E731
    if ms is not None and unit is None and w.mason_need:  # 15.2: lower part, then the vault part with a master
        vs = float(ms["vault_share"])
        lower = Task("build", bchunks(1 - vs), fb)
        lower.mason_lower = True  # O28: the lower part runs normally (skill credit at its completion)
        vault = Task("build", bchunks(vs), fb)
        vault.gate = "mason"
        vault.skill_credit = False  # O28 (SCENARIOS.md 15.2): the vault part earns no skill credit
        vault.helper_credit = False
        vault.blocked = not for_estimate
        if lower.chunks:
            tasks.append(lower)
        else:
            vault.mason_request = True  # nothing below the vault: ask at once (tower start)
        tasks.append(vault)
    else:
        tasks.append(Task("build", bchunks(1.0), fb))
    out = [tk for tk in tasks if tk.chunks or tk.gate is not None]
    return out, tonnes + rub_t  # 14.7: the rubble tonnes count back into the tower's tonnes


def tower_masses(a, t, face):
    if t < a.towers:
        return a.tower_masses(t, face)
    w = a.w3
    u = w.units[t - a.towers]
    base = w.unit_blk.get(u["k"])
    if base is None:  # 12: own stream default_rng([seed, uid_int, 1301, k]), headline block law, site mass factor
        rng = np.random.default_rng([a.seed, a.uidn, 1301, int(u["k"])])
        base, _tw = mech.draw_blocks(rng, a.p, 1, a.mf_site, tonnes=u["tonnes"])
        w.unit_blk[u["k"]] = base
    return base  # O1: the site's mass factor for every face


# =========================================================================== execution (one season)
def run_tasks(a, tasks, builders, hpd, days, helper, on_task_done, on_hours, clock, t_abs0, levy=None, stop=None):
    """community.run_tasks with the wave-3 gates and extra hands: a blocked gate task (lintel waiting for hands,
    vault waiting for a master) stops the season; a vault whose master arrives later idles until then; the levied
    party (15.1) and the master (15.2) add hands at factor 1. The helper of a task is task.slot (O3).
    Addendum j: the model calls this only in runs with no help switch (levy is then None and no slot is set); help
    runs use helptime.SeasonSim, where levied and requested help are parts performed on the helper's capacity."""
    t = 0.0
    while t < days - EPS and tasks:
        task = tasks[0]
        if not task.chunks:
            tasks.pop(0)
            if clock is not None:
                clock[0] = t
            on_task_done(task)
            continue
        if stop is not None and stop(task, t_abs0 + t):  # OP282: a repair comes first (execute_season)
            break
        if task.blocked:
            break
        ready = task.ready_abs
        if ready is not None and ready > t_abs0 + t + EPS:
            t = min(days, ready - t_abs0)  # idle until the master arrives
            continue
        hs = task.slot if task.slot is not None else (helper if helper is not None and helper.task is task else None)
        ch = task.chunks[0]
        fo = task.factor if ch.disc else 1.0
        hh = 0.0
        if hs is not None and ch.join and hs.used < hs.days - EPS:
            hh = float(hs.hands) if ch.relay else float(min(hs.hands, max(0.0, ch.cap - builders)))
        fh = hs.factor if (hh > 0 and ch.disc) else 1.0
        mh_ = 1.0 if (ready is not None and task.gate == "mason") else 0.0  # the master: one extra performer
        lh, lslot = 0.0, None
        if levy is not None and ch.join and not ch.relay and task.stage in ("quarry", "dress", "build"):
            lslot = levy.slot(a, task)
            if lslot is not None and levy.left(lslot.j) > EPS:  # ADD-4 S2: the levied days actually booked so far
                lh = float(min(lslot.hands, max(0.0, ch.cap - builders - hh)))
        left = days - t
        hleft = (hs.days - hs.used) if hh > 0 else math.inf
        lleft = levy.left(lslot.j) if lh > 0 else math.inf
        if not ch.relay:
            rate = hpd * (builders / fo + hh / fh + lh + mh_)
            t_fin = ch.amt / rate
            dt = min(t_fin, left, hleft, lleft)
            if dt >= t_fin:
                ch.amt = 0.0
            else:
                ch.amt -= rate * dt
            own_h, hel_h = hpd * builders * dt, hpd * hh * dt
        else:
            ro, rh = hpd * builders, hpd * hh
            if ch.amt2 > EPS:
                t_o = ch.amt2 / ro
                t_h = ch.amt / rh if rh > 0 and ch.amt > EPS else math.inf
                dt = min(t_o, t_h, left, hleft)
                ch.amt2 = 0.0 if dt >= t_o else ch.amt2 - ro * dt
                if rh > 0 and ch.amt > EPS:
                    ch.amt = 0.0 if dt >= t_h else ch.amt - rh * dt
                    hel_h = rh * dt
                else:
                    hel_h = 0.0
                own_h = ro * dt
            else:
                t_fin = ch.amt / (ro + rh)
                dt = min(t_fin, left, hleft)
                ch.amt = 0.0 if dt >= t_fin else ch.amt - (ro + rh) * dt
                own_h, hel_h = ro * dt, rh * dt
        if hel_h > 0:
            hs.used += dt
            hs.hours += hel_h
            if ch.disc:
                hs.base += hel_h / fh
                hs.dh += hel_h  # ADD-7b: helper and owner hours while the helper is joined (hands share f)
                hs.oh += own_h
        on_hours(ch.label, own_h, hel_h)
        if lh > 0:
            lv = hpd * lh * dt
            levy.book(a, lslot, task.stage, lv, dt)
            a.mh[ch.label] += lv
            a.mh_helpers += lv
            a.tower_all_h += lv
            a.w3.mh_levy += lv
            charge(a, lv)
        if mh_ > 0:
            mv = hpd * dt
            a.mh[ch.label] += mv
            a.mh_helpers += mv
            a.tower_all_h += mv
            a.w3.mh_master += mv
            charge(a, mv)
        t += dt
        if ch.done():
            task.chunks.pop(0)
            if not task.chunks:
                tasks.pop(0)
                if clock is not None:
                    clock[0] = t
                on_task_done(task)
    return t


def charge(a, h, task=None):
    """O27 (SCENARIOS.md 13 'mean charged MH per finished tower'): every MH charged to the site (own work, help, levy,
    master, lintel help and walks, helper walks, brokers) is booked to the tower under way (a helper's walk to the
    tower of the task it joined)."""
    w = a.w3
    if w is None:
        return
    t = getattr(task, "tower_idx", None) if task is not None else None
    t = a.tower if t is None else t
    w.tcharged[t] = w.tcharged.get(t, 0.0) + h


def execute_season(a, season, snap):
    """Community.execute_season with the wave-3 additions: repairs (13), gates and extra hands (14.10, 15).
    Runs with no help switch only (no requests, levy or lintel); help runs use helptime.SeasonSim (addendum j).
    OP282 (13 "competes with its other work"; addendum j order): the pool here is the own head task and the open repair
    tasks; the hands go to the first in chain-stage order then creation order (repair: build, key 4, created at its
    draw), so a repair waits for an own head of an earlier stage or an earlier-created build task, and takes the hands
    while the head is a later-created build task, is blocked at its gate, or waits for its master (15.2). Days left
    after the last tower is finished (DONE / PAUSED) go to the repairs. Without open repairs: as before."""
    from .community import ACTIVE
    p = a.p
    hpd = p["time"]["hours_per_day"]
    sd = p["time"]["season_days"]
    days = days0 = a.own_days()
    if a.status != ACTIVE:
        return []
    W = a.world

    def on_hours(label, own_h, hel_h):
        a.mh[label] += own_h + hel_h
        a.mh_own += own_h
        a.mh_helpers += hel_h
        a.tower_own_h += own_h
        a.tower_all_h += own_h + hel_h
        charge(a, own_h + hel_h)

    clock = [0.0]
    start = [0.0]

    def on_task_done(task):
        a.task_done_credit(task)  # ADD-7b: one credit per stage task, to the owner or one helper
        t_abs = season * sd + start[0] + clock[0]
        if task.mason_lower and a.tasks and a.tasks[0].gate == "mason":
            W.masons.request(a, a.tasks[0], t_abs)
        if not a.tasks:
            a._t_in_season = start[0] + clock[0]
            if W.masons is not None and a.w3.master is not None:
                W.masons.release(a, t_abs)
            finish_tower(a, season, snap, t_abs)

    levy = W.levy
    w = a.w3
    while days > EPS and a.status == ACTIVE:
        start[0] = days0 - days
        t_now = season * sd + start[0]
        if a.tasks and a.tasks[0].mason_request:
            a.tasks[0].mason_request = False
            W.masons.request(a, a.tasks[0], t_now)
        if w.repairs and a.tasks and repair_first(a, a.tasks[0], t_now):
            hd = a.tasks[0]
            lim = days
            if not hd.blocked and _task_key(hd) < w.repairs[0].key():  # the head waits for its master: until then
                lim = min(days, hd.ready_abs - t_now)
            days -= lim - repair_one(a, lim)
            continue
        stop = (lambda tk, t_abs: repair_first(a, tk, t_abs)) if w.repairs else None
        used = run_tasks(a, a.tasks, a.builders, hpd, days, None, on_task_done, on_hours, clock, t_now, levy, stop)
        days -= used
        if a.status == ACTIVE and a.tasks and a.tasks[0].blocked:
            if w.repairs:
                continue
            break
        if used <= 0.0 and a.status == ACTIVE and a.tasks and not a.tasks[0].mason_request:
            if w.repairs and repair_first(a, a.tasks[0], t_now):
                continue
            raise RuntimeError(f"no progress for {a.UID}")
    if days > EPS and w.repairs:  # OP282: finished or paused this season: the rest of its days go to its repairs
        repair_work(a, days)
    return a.slot_reports()


def _task_key(task):
    from .helptime import STAGE_KEY
    return (STAGE_KEY.get(task.stage, 4), task.seq)


def repair_first(a, task, t_abs):
    """OP282: the community's first open repair task comes before its own head task `task` at absolute time t_abs:
    the head is later in the order (a build task created after the repair) or cannot be worked (blocked at its gate,
    or its master arrives later, 15.2)."""
    if task.blocked or _task_key(task) > a.w3.repairs[0].key():
        return True
    return task.ready_abs is not None and task.ready_abs > t_abs + EPS


def finish_tower(a, season, snap, t_abs):
    """Community.finish_tower plus the per-tower charged MH (13) and the staged pause (10.1)."""
    from .community import DONE
    if a.tower < a.towers:
        a.w3.tower_mh.append(a.tower)  # finished real towers (their charged MH: w3.tcharged, O27)
    a.finish_tower(season, snap, defer_start=True)
    if a.status == DONE:
        return
    if a.tower >= a.tower_limit:  # 10.1: the keep is built; the site pauses until its additions' cohort starts
        a.status = PAUSED
        a.tasks = []
        return
    a.start_tower(snap)


def repair_one(a, days):
    """13 / OP282: the community's hands on its FIRST open repair task (factor 1, no help) for at most `days` days;
    returns the days left. Recorded in mh_repair only (R5: mh_repair = the MH of every repair task assigned,
    mh_repair_done = the part worked by the island's end)."""
    w = a.w3
    if w is None or not w.repairs or days <= EPS:
        return days
    rate = a.p["time"]["hours_per_day"] * a.builders
    r = w.repairs[0]
    dt = min(days, r.amt / rate)
    h = dt * rate if dt < r.amt / rate else r.amt
    r.amt -= h
    if r.amt < 1e-9:
        w.repairs.pop(0)
    w.mh_repair_done += h
    return days - dt


def repair_work(a, days):
    """13 / OP282: the open repair tasks in creation order for at most `days` days (a pool with nothing else in it:
    no help runs, a finished / paused community); returns the days left. Help runs: helptime.SeasonSim."""
    while a.w3 is not None and a.w3.repairs and days > EPS:
        days = repair_one(a, days)
    return days


# =========================================================================== levy (15.1)
class LevySlot:
    __slots__ = ("j", "hands", "left", "task", "season")

    def __init__(self, j, hands, left, task, season):
        self.j, self.hands, self.left, self.task, self.season = j, hands, left, task, season


class Levy:
    """15.1: seats (TWR_N >= min_towers) levy one non-defector community per quarry / dress / build task: the first on
    the seat's list (non-seats within R_m by distance, then index) with levy days left this season; it joins with
    share x B_j hands (capped); no draw, no trust.
    ADD-4 S2: the levied days per community and season (the days its levied party works, for any seat) may not exceed
    `days`; the check uses the days actually booked (live, shared by every slot of j), and any excess carries to the
    next season (its allowance = days - excess). Was: a man-hour budget days x share x B_j x hours_per_day, so a
    party joined with capped hands could be levied for more than `days` days."""

    def __init__(self, p, sites, model):
        from scipy.spatial import cKDTree
        lv = sw(p, "levy")
        self.share = float(lv["share"])
        self.days = float(lv["days"])
        self.hpd = float(p["time"]["hours_per_day"])
        self.model = model
        tw = sites["TWR_N"].to_numpy()
        seat = tw >= int(lv["min_towers"])
        xy = sites[["x", "y"]].to_numpy(float)
        tree = cKDTree(xy)
        R = float(lv["R_m"])
        self.lists = {}
        for i in np.flatnonzero(seat):
            js = [j for j in tree.query_ball_point(xy[i], R) if not seat[j] and j != i]
            dd = np.hypot(xy[js, 0] - xy[i, 0], xy[js, 1] - xy[i, 1]) if js else np.zeros(0)
            keep = [(float(dm), int(j)) for dm, j in zip(dd, js) if dm <= R]
            self.lists[int(i)] = [j for _dm, j in sorted(keep)]
        self.used = {}  # levied days booked this season per community (ADD-4 S2)
        self.carry = {}  # levied days beyond the allowance, carried to the next season
        self.season = -1

    def allowed(self, j):
        return self.days - self.carry.get(j, 0.0)

    def left(self, j):
        """Levy days j has left this season (allowance minus the days booked)."""
        return self.allowed(j) - self.used.get(j, 0.0)

    def new_season(self, season):
        carry = {}
        for j in set(self.used) | set(self.carry):
            ex = self.used.get(j, 0.0) - self.allowed(j)
            if ex > EPS:
                carry[j] = ex
        self.carry = carry
        self.season = season
        self.used = {}

    def slot(self, a, task):
        """One levied community per task (addendum j: its part stays with it until done), chosen when the task
        first works; if no community on the list has levy days left, tried again in a later season."""
        lst = self.lists.get(a.idx)
        if not lst:
            return None
        got = task.levy
        if got is not None and (got[0] == self.season or got[1] is not None):
            return got[1]
        agents = self.model.world.agents
        for j in lst:
            b = agents[j]
            if b.defector:
                continue
            if self.left(j) > EPS:
                s = LevySlot(j, self.share * b.builders, self.left(j), task, self.season)
                task.levy = (self.season, s)
                return s
        task.levy = (self.season, None)
        return None

    def book(self, a, s, stage, h, days):
        """h levied MH worked in `days` days by j's levied party (ADD-4 S2: the days count against j's allowance)."""
        self.used[s.j] = self.used.get(s.j, 0.0) + days
        b = self.model.world.agents[s.j]
        b.mh_given[stage] += h
        a.edges[(s.j, stage, "levy")] += h


# =========================================================================== master masons (15.2)
class Masons:
    """15.2: pool slots p0 + towers_r // per_new + 1 per region; masters (extra performers, hours_per_day each) serve
    their region's queue first in, first out; the nearest free master walks to the site at return_walk_ms (own task,
    not charged; the first job of a new master has no walk); released when the tower finishes; every per_new vaults
    built in a region add a master at that site, up to the slot limit."""

    def __init__(self, p, sites, model, static):
        ms = sw(p, "masons")
        self.per_new = int(ms["per_new"])
        self.walk = float(p["transport"]["return_walk_ms"])
        self.hpd = float(p["time"]["hours_per_day"])
        self.sd = float(p["time"]["season_days"])
        tw = sites["TWR_N"].to_numpy()
        ex = set(ms.get("exempt_types") or [])
        types = sites["TYPE"].tolist()
        need = np.array([types[i] not in ex and (ms["need"] != "complex" or tw[i] >= 2) for i in range(len(tw))])
        if ms["need"] not in ("tholos", "complex"):
            raise ValueError(f"switch.masons need {ms['need']!r}")
        self.need = need
        reg = static.region if static.region is not None else np.zeros(len(tw), dtype=np.int64)
        self.reg = reg
        self.x, self.y = sites["x"].to_numpy(float), sites["y"].to_numpy(float)
        pool0 = int(ms["pool0"])
        n_need = int(need.sum())
        self.on_assign = None  # addendum j: helptime.SeasonSim reacts to a master assigned mid-season
        self.masters = {}  # region -> list of [loc idx or None, busy site or None, free_at abs day]
        self.slots, self.built, self.queue = {}, {}, {}
        for r in sorted(set(reg.tolist())):
            m = need & (reg == r)
            if static.region is not None:  # regional pools apportioned by needing SITES (CHECK.md 4.9)
                p0 = max(1, int(round(pool0 * int(m.sum()) / n_need))) if n_need else 1
            else:
                p0 = pool0
            towers_r = int(tw[m].sum())
            self.slots[r] = p0 + towers_r // self.per_new + 1
            self.masters[r] = [[None, None, 0.0] for _ in range(p0)]
            self.built[r] = 0
            self.queue[r] = []

    def _arrive(self, m, i, t):
        dist = 0.0 if m[0] is None else math.hypot(self.x[m[0]] - self.x[i], self.y[m[0]] - self.y[i])
        return max(t, m[2]) + dist / self.walk / 3600.0 / self.hpd

    def _assign(self, r, m, a, task, t):
        m[1] = a.idx
        task.ready_abs = self._arrive(m, a.idx, t)
        task.blocked = False
        a.w3.master = m
        if self.on_assign is not None:
            self.on_assign(a)

    def request(self, a, task, t):
        r = int(self.reg[a.idx])
        free = [m for m in self.masters[r] if m[1] is None]
        if free and not self.queue[r]:
            m = min(free, key=lambda m: (0.0 if m[0] is None else
                                         math.hypot(self.x[m[0]] - self.x[a.idx], self.y[m[0]] - self.y[a.idx]),
                                         m[2]))
            self._assign(r, m, a, task, t)
        else:
            self.queue[r].append((a, task, t))

    def release(self, a, t):
        r = int(self.reg[a.idx])
        m = a.w3.master
        a.w3.master = None
        m[0], m[1], m[2] = a.idx, None, t
        self.built[r] += 1
        if self.built[r] % self.per_new == 0 and len(self.masters[r]) < self.slots[r]:
            self.masters[r].append([a.idx, None, t])
        self._serve(r)

    def _serve(self, r):
        q = self.queue[r]
        while q:
            free = [m for m in self.masters[r] if m[1] is None]
            if not free:
                return
            a, task, t = q.pop(0)
            m = min(free, key=lambda m: (0.0 if m[0] is None else
                                         math.hypot(self.x[m[0]] - self.x[a.idx], self.y[m[0]] - self.y[a.idx]),
                                         m[2]))
            self._assign(r, m, a, task, t)

    def stats(self):
        return {str(r): {"masters": len(v), "slots": self.slots[r], "vaults_built": self.built[r]}
                for r, v in self.masters.items()}


# =========================================================================== feast attraction (11.2)
def consider_feast(a, owner_idx, dist_km, snap_self, backlog=None):
    """11.2: the acceptance logit gains + beta4 surplus_t(asking community) for every non-tie, non-fixed request
    (surplus_t = surplus_share P / 1000 of the asker, central parameters, 1.5 km table). backlog: the helper's
    backlog_days for the logit (Community.accept_backlog: live in help runs, audit J1); None = the snapshot's."""
    c = a.p["cooperation"]
    if c.get("accept_fixed") is not None:
        pr = float(c["accept_fixed"])
    else:
        tr = a.trust.get(owner_idx, c["trust0"]) if c["trust"] else c["trust0"]
        bl = snap_self[5] if backlog is None else backlog
        z = c["beta0"] + c["beta1"] * tr - c["beta2"] * bl - c["beta3"] * dist_km \
            + a.w3.feast * a.world.agents[owner_idx].w3.surplus_t
        pr = 0.0 if -z > 709.0 else 1.0 / (1.0 + math.exp(-z))
    return bool(a.rng.random() < pr)


# =========================================================================== lintels (14.10): asks at season start
def lintel_asks(model, act, snap):
    """14.10: an owner whose blocked lintel is reached this season (season plan, O26: it asks in the season the haul
    ends, not only when the lintel is the head task at a season start) asks neighbours within R_m (ordered by trust,
    then distance) in turn by the normal request rule, up to max_asks; each acceptance adds that helper's whole party
    until the hands suffice. After fallback_seasons failed seasons the own party moves it alone at the same labour."""
    from . import helptime as mht
    from .community import WAITING
    p = model.p
    li = sw(p, "lintel")
    c = p["cooperation"]
    hpd = p["time"]["hours_per_day"]
    W = model.world
    for i in act:
        a = model.agents[i]
        task = None
        for k, _t0 in a.season_plan():
            tk = a.tasks[k]
            if tk.gate == "lintel" and tk.blocked:
                task = tk
                break
        if task is None:
            continue
        crew, mh = task.lintel
        if a.w3.lintel_waits >= int(li["fallback_seasons"]):
            task.blocked = False  # the own party moves it at the same labour
            a.w3.lintel_waits = 0
            continue
        cands = []
        for (j, dk, th) in a.neighbours:
            s = snap.get(j)
            if s is None or s[0] == WAITING:
                continue
            cands.append((-a.trust.get(j, c["trust0"]), dk, j))
        cands.sort()
        hands = a.builders
        acc = []
        f0 = a.faces[0]
        qx, qy = f0.get("qx"), f0.get("qy")
        for (_mt, dk, j) in cands[:int(li["max_asks"])]:
            b = model.agents[j]
            dm = math.hypot(W.x[j] - qx, W.y[j] - qy) if qx is not None else dk * 1000.0
            walk_h = dm / p["transport"]["return_walk_ms"] / 3600.0
            ok, busy = b.consider(i, dk, snap[j], 0, walk_h / hpd)
            tr = a.trust.get(j, c["trust0"])
            if ok:
                acc.append((j, b.builders, dk, walk_h))
                hands += b.builders
                if hands >= crew:
                    break
            elif not busy and c["trust"]:
                a.trust[j] = mech.trust_after(p, tr, False, j in a.helped)
        if hands < crew:
            a.w3.lintel_waits += 1
            continue
        a.w3.lintel_waits = 0
        for (j, h, dk, walk_h) in acc:
            b = model.agents[j]
            share = mh * h / hands
            walk = h * walk_h
            if c["trust"]:
                a.trust[j] = mech.trust_after(p, a.trust.get(j, c["trust0"]), True, False)
            # addendum j: the helper's share and walk are a help part, performed on its own capacity when the lintel
            # is reached (helptime.SeasonSim books it to the owner's mh_lintel and as given by j as it is worked)
            mht.make_lintel_part(a, b, task, h, share, walk, W.next_seq())
            model._touched.add(j)
            b.helped.add(i)
            b.n_help_given += 1
            a.n_help_recv += 1
            model._snap_dirty.add(j)
        task.chunks[0].amt = mh * a.builders / hands
        task.blocked = False


# =========================================================================== collapse and repair (13)
def maintenance_draws(model):
    """13: each season start, n ~ Binomial(towers finished so far, p_collapse) per site from default_rng([seed, 1401])
    (one island stream, sites in index order); n > 0 gives a repair task of repair_frac x mean charged MH per
    finished tower x n."""
    mt = sw(model.p, "maintenance")
    fin = np.zeros(model.n, dtype=np.int64)
    for i, a in model.agents.items():
        fin[i] = len(a.w3.tower_mh)
    k = model._maint_rng.binomial(fin, float(mt["p_collapse"]))
    for i in np.flatnonzero(k):
        a = model.agents[int(i)]
        tm = tower_charged_list(a)
        h = float(mt["repair_frac"]) * (sum(tm) / len(tm)) * int(k[i])
        a.w3.repairs.append(Repair(h, model.world.next_seq()))  # OP282: one new build-stage task per draw
        a.w3.mh_repair += h
        model._snap_dirty.add(int(i))  # OP283: its backlog_days counts the repair (C38 cache)  # R5: the repair task's MH is recorded when it is assigned
    return int(k.sum())


def tower_charged_list(a):
    """O27: charged MH of each finished real tower (own + help work, levy, master, lintel help and walks, helper walks,
    brokers)."""
    w = a.w3
    return [w.tcharged.get(t, 0.0) for t in w.tower_mh]


def repair_only(model, season):
    """Runs with no help switch: repairs of communities that are not ACTIVE (finished, or paused staged sites) in their
    own days; their pool holds nothing else (no help parts). Help runs: helptime.SeasonSim (OP282)."""
    from .community import ACTIVE
    for i, a in model.agents.items():
        if a.status != ACTIVE and a.w3.repairs:
            repair_work(a, a.own_days())


# =========================================================================== outputs (section 22)
def s22_columns(a):
    w = a.w3
    return {"mh_repair": w.mh_repair, "mh_repair_done": w.mh_repair_done, "mh_levy": w.mh_levy,
            "mh_master": w.mh_master, "tower_mh_sum": float(sum(tower_charged_list(a))), "n_units": len(w.units),
            "builders_final": a.builders,
            "vf": w.vf, "hf": w.hf}


def island_extras(model):
    out = {}
    if model.world.masons is not None:
        out["masons"] = model.world.masons.stats()
    if model.units is not None:
        out["n_units_per_cohort"] = [len(u) for u in model.units]
    return out


def s22_frame(model, out, sites, cols):
    """sites_s22.csv with the switches (C70): the stage columns include the switch breakouts (found -> quarry,
    fillcarry and lintel -> transport), so the stage columns + walk add to mh_total; the switch columns follow.
    mh_repair is outside mh_total (13); the post-hoc expected repair uses island end = max finish_day."""
    S = switches(model.p)
    sc = sites.set_index("idx")
    idx = sites["idx"].to_numpy()
    add = {"found": "mh_quarry", "fillcarry": "mh_transport", "lintel": "mh_transport"}
    for lab, stage in add.items():
        if f"mh_{lab}" in sc:
            v = sc.loc[idx, f"mh_{lab}"].to_numpy(float)
            out[stage] = out[stage].to_numpy(float) + v
            out[f"mh_{lab}"] = v
    c = pd.DataFrame([cols[i] for i in idx])
    for k in ("mh_levy", "mh_master"):
        if (k == "mh_levy" and S.get("levy") is not None) or (k == "mh_master" and S.get("masons") is not None):
            out[k] = c[k].to_numpy(float)
    if S.get("phase_order") is not None and S["phase_order"].get("addition_crew_factor") is not None:
        out["builders_additions"] = c["builders_final"].to_numpy()
    if S.get("type_cost") is not None or S.get("size_draw") is not None:
        out["volume_factor"] = c["vf"].to_numpy(float)
        out["height_factor"] = c["hf"].to_numpy(float)
    if S.get("extra_units") is not None or S.get("rifascio") is not None:
        out["n_extra_units"] = c["n_units"].to_numpy()
    mt = S.get("maintenance")
    if mt is not None:
        out["mh_repair"] = c["mh_repair"].to_numpy(float)
        out["mh_repair_done"] = c["mh_repair_done"].to_numpy(float)
        fd = out["finish_day"].to_numpy()
        end = int(fd.max())  # island end (day index of the last finished work)
        rem = np.maximum(0.0, float(mt["occupation_years"]) - (end - fd + 1) / 90.0)
        rem = np.where(fd >= 0, rem, 0.0)
        out["occupation_remaining_years"] = rem
        out["repair_expected_mh"] = float(mt["p_collapse"]) * float(mt["repair_frac"]) \
            * c["tower_mh_sum"].to_numpy(float) * rem
    return out
