"""Output writing (INTERFACE part B): per seed, per-site MH by stage, helper edges, trust/alliance edges,
island totals; every file carries the run signature."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .community import LABELS


def write_seed(outdir, seed, sig, model, results, n_total_sites, meta):
    rows, edges, trust = results
    d = Path(outdir) / f"seed_{seed:03d}"
    d.mkdir(parents=True, exist_ok=True)
    sites = pd.DataFrame(rows)
    sites.insert(0, "seed", seed)
    sites["run_signature"] = sig
    sites.to_csv(d / "sites.csv", index=False)
    uid = sites.set_index("idx")["UID"]
    e = pd.DataFrame(edges, columns=["helper_idx", "owner_idx", "stage", "kind", "mh"])
    e = (e.pivot_table(index=["helper_idx", "owner_idx", "stage"], columns="kind", values="mh", aggfunc="sum")
         .reindex(columns=["work", "walk"]).fillna(0.0).reset_index()) if len(e) else \
        pd.DataFrame(columns=["helper_idx", "owner_idx", "stage", "work", "walk"])
    e.insert(0, "helper_UID", [uid[i] for i in e["helper_idx"]])
    e.insert(1, "owner_UID", [uid[i] for i in e["owner_idx"]])
    e = e.rename(columns={"work": "mh_work", "walk": "mh_walk"}).drop(columns=["helper_idx", "owner_idx"])
    e["run_signature"] = sig
    e.to_csv(d / "helpers.csv", index=False)
    tmap = {(a, b): v for a, b, v in trust}
    thr = model.p["cooperation"]["alliance_threshold"]
    t0 = model.p["cooperation"]["trust0"]
    pairs = sorted({(min(a, b), max(a, b)) for a, b, _ in trust})
    tr = pd.DataFrame([(uid[a], uid[b], tmap.get((a, b), t0), tmap.get((b, a), t0)) for a, b in pairs],
                      columns=["UID_a", "UID_b", "trust_ab", "trust_ba"])
    tr["alliance"] = ((tr["trust_ab"] >= thr) & (tr["trust_ba"] >= thr)).astype(int)
    tr["run_signature"] = sig
    tr.to_csv(d / "trust.csv", index=False)
    fu = getattr(model, "face_use", None)
    if fu is not None:  # reporting only (D034): face mode per committed tower
        f = pd.DataFrame(fu, columns=["UID", "tower", "mode", "face_id", "face_rank", "relay_idx"])
        f["run_signature"] = sig
        f.to_csv(d / "face_use.csv", index=False)

    fin = sites[sites["finish_season"] >= 0]
    coh = sites.groupby("cohort").agg(residents=("residents", "sum"), builders=("builders", "sum"),
                                      n=("UID", "size"))
    island = {
        "run_signature": sig, "seed": seed, "scenario": meta["scenario"],
        "n_sites": int(len(sites)), "n_sites_island": int(n_total_sites),
        "pct_nuraghi_in_simulation": 100.0 * len(sites) / n_total_sites,
        "pct_nuraghi_finished": 100.0 * len(fin) / max(1, len(sites)),
        "total_mh": float(sites["mh_total"].sum()),
        "mh_by_stage": {lab: float(sites[f"mh_{lab}"].sum()) for lab in getattr(model, "labels", LABELS)},
        "mh_by_helpers": float(sites["mh_by_helpers"].sum()),
        "seasons_to_finish_all": int(model.season),
        # OP085 R2 (SCENARIOS.md 22): island time = (max finish_day + 1) / 90 phased, the latest finish season unphased
        "calendar_years_to_finish_all": island_time(model, sites)[0],
        "mean_years_per_nuraghe": float(fin["years"].mean()) if len(fin) else None,
        "residents_total": float(sites["residents"].sum()),
        "builders_total": int(sites["builders"].sum()),
        "per_cohort": {int(k): {"residents": float(v.residents), "builders": int(v.builders), "n": int(v.n),
                                "start_season": int(model.cohort_start.get(int(k), -1)),
                                "finish_season": int(model.cohort_finish.get(int(k), -1))}
                       for k, v in coh.iterrows()},
        "max_active_cohort_residents": float(coh["residents"].max()),
        "population_ceiling_redraws": [list(map(lambda x: x if not isinstance(x, (np.bool_,)) else bool(x), c))
                                       for c in model.ceiling_info if c[1]],
        # ADD-4 S3: the ceiling checked against all existing communities' residents exceeded it (redraw rule applied)
        "ceiling_binding": bool(getattr(model, "ceiling_binding", False)),
        # ADD-4 S1: shares of the towers started: relay chosen (strategy) / relay hand-off actually made (helper hauled)
        **relay_shares(sites),
        # ADD-4 L5 (D062): island-wide 95th-percentile site finish (seasons from season 0)
        "island_years_p95": island_years_p95(model, sites),
        "n_help_events": int(sites["n_help_received"].sum()),
        "n_alliances": int(tr["alliance"].sum()),
        "finished": bool(model.finished),
    }
    (d / "island.json").write_text(json.dumps(island, sort_keys=True, indent=1))
    if getattr(model, "s22", None) is not None:
        write_s22(d, seed, sig, model, sites)
    return island


def relay_shares(sites):
    """ADD-4 S1: relay_share_chosen = towers whose relay was chosen / towers started; relay_share_made = towers whose
    relay hand-off was executed (a helper hauled leg 1) / towers started."""
    n = int(sites["n_towers_started"].sum()) if "n_towers_started" in sites else 0
    if n <= 0:
        return {"relay_share_chosen": None, "relay_share_made": None}
    return {"relay_share_chosen": float(sites["n_relay_towers"].sum()) / n,
            "relay_share_made": float(sites["n_relay_made"].sum()) / n}


P95 = 95  # ADD-4 L5: the percentile of island_years_p95 (the measure's name)


def island_years_p95(model, sites):
    """ADD-4 L5 (redefined by the lead, 5 Nov, D062; reporting only): the island-wide 95th percentile (numpy linear)
    of the site finish in seasons from season 0, (finish_day + 1) / season_days (C33 finish day); one number per seed,
    never above the calendar span. (Replaces the per-cohort sum, which double-counts when cohorts overlap.)
    None if a site is unfinished or the section-22 extras are missing."""
    s22 = getattr(model, "s22", None)
    fs = sites["finish_season"].to_numpy()
    if s22 is None or not bool(model.finished) or len(fs) == 0 or (fs < 0).any():
        return None
    sd = int(model.p["time"]["season_days"])
    ext = {i: t for i, t, _tn in s22}
    fin = np.array([(finish_day(f, ext[i], sd) + 1) / sd for i, f in zip(sites["idx"], fs)])
    return float(np.percentile(fin, P95))


ISLAND_TIME_DAYS = 90  # SCENARIOS.md sections 17/22: island time divides by 90 even when season_days changes


def island_time(model, sites):
    """(island time, rule) of SCENARIOS.md 22: phased (max finish_day + 1) / 90, unphased the latest finish season
    (1-based); None if a site is unfinished or the section-22 extras are missing."""
    s22 = getattr(model, "s22", None)
    phased = not getattr(model, "unphased", False)
    rule = "(max finish_day + 1) / 90" if phased else "latest finish season (1-based: max finish_season + 1)"
    if s22 is None:
        return None, rule
    sd = int(model.p["time"]["season_days"])
    ext = {i: t for i, t, _tn in s22}
    fs = sites["finish_season"].to_numpy()
    if not bool(model.finished) or (fs < 0).any() or len(fs) == 0:
        return None, rule
    if phased:
        fd = max(finish_day(f, ext[i], sd) for i, f in zip(sites["idx"], fs))
        return (fd + 1) / ISLAND_TIME_DAYS, rule
    return int(fs.max()) + 1, rule


def finish_day(season, t_in_season, season_days):
    """Day index (0-based, day 0 = first day of season 0) in which the last work of a site was done:
    continuous time t in the season covers days [floor, ceil); work ending at t lies in day ceil(t) - 1 (C33)."""
    if season < 0:
        return -1
    return int(season) * int(season_days) + max(0, int(math.ceil(t_in_season - 1e-9)) - 1)


def write_s22(d, seed, sig, model, sites):
    """SCENARIOS.md section 22 (engine A) per-site file sites_s22.csv and island_s22.json (C33).
    A separate file so that sites.csv / island.json keep their bytes."""
    sd = int(model.p["time"]["season_days"])
    ext = {i: (t, tn) for i, t, tn in model.s22}
    phased = not getattr(model, "unphased", False)
    rows = []
    for r in sites.itertuples(index=False):
        t, tn = ext[r.idx]
        fd = finish_day(r.finish_season, t, sd) if r.finish_season >= 0 else -1
        rows.append({
            "seed": seed, "UID": r.UID, "TWR_N": r.TWR_N, "builders": r.builders,
            "mh_total": r.mh_total, "mh_own": r.mh_own, "mh_received": r.mh_by_helpers, "mh_given": r.mh_given,
            # OP085 R1 (PARAMETERS.md 97: split cuts are quarry-task labour): mh_quarry includes the splits
            "mh_quarry": r.mh_quarry + r.mh_split, "mh_dress": r.mh_dress, "mh_transport": r.mh_transport,
            "mh_build": r.mh_build, "mh_lift": r.mh_lift, "mh_setup": r.mh_setup,
            "mh_track": getattr(r, "mh_track", 0.0),
            "mh_walk": r.mh_helper_walk,
            "start_season": r.start_season, "finish_season": r.finish_season, "tonnes": tn,
            "phase": int(r.cohort) if phased else "",
            "start_day": int(r.start_season) * sd if r.start_season >= 0 else -1,
            "finish_day": fd,
            "finish_t_in_season": t,
        })
    out = pd.DataFrame(rows)
    w3c = getattr(model, "w3_cols", None)
    if w3c is not None:  # wave 3 (C70): switch breakouts inside their stage column, plus the switch columns
        from .wave3 import s22_frame
        out = s22_frame(model, out, sites, w3c)
    out["run_signature"] = sig
    out.to_csv(d / "sites_s22.csv", index=False)
    done = out[out["finish_season"] >= 0]
    all_done = bool(model.finished) and len(done) == len(out)
    if phased:
        t_island = (int(done["finish_day"].max()) + 1) / ISLAND_TIME_DAYS if all_done else None
        rule = "(max finish_day + 1) / 90"
    else:
        t_island = int(done["finish_season"].max()) + 1 if all_done else None
        rule = "latest finish season (1-based: max finish_season + 1)"
    isl = {"run_signature": sig, "seed": seed, "engine": "A", "phased": phased,
           "island_mh": float(out["mh_total"].sum()), "island_time": t_island, "island_time_rule": rule,
           "max_finish_day": int(done["finish_day"].max()) if len(done) else None,
           "max_finish_season": int(done["finish_season"].max()) if len(done) else None,
           "season_days": sd, "n_sites": int(len(out)), "n_finished": int(len(done)), "finished": all_done,
           "island_tonnes": float(out["tonnes"].sum())}
    if w3c is not None:
        isl["wave3"] = getattr(model, "w3_island", {})
        for c in [c for c in out.columns if c in ("mh_repair", "mh_repair_done", "mh_found", "mh_fillcarry",
                                                    "mh_lintel", "mh_levy", "mh_master", "repair_expected_mh")]:
            isl["wave3"][f"island_{c}"] = float(out[c].sum())
    (d / "island_s22.json").write_text(json.dumps(isl, sort_keys=True, indent=1))
    return isl
