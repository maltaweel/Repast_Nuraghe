"""Entry point.

mpirun --allow-run-as-root -n N .venv/bin/python -m model.run --config config.yaml \
    --params data/inputs/params/parameters_headline.yaml --scenario headline_P10 --seeds 1 100 \
    [--subset uids.txt] --out results/<version>/<scenario>/
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path

from mpi4py import MPI

from . import derived, inputs, outputs, params
from . import mechanisms as mech
from . import networks as mnet
from . import towerbase as mtb
from . import wave3 as mw3
from .sim import Model


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--params", required=True)
    ap.add_argument("--scenario", default="headline_P10")
    ap.add_argument("--seeds", nargs=2, type=int, default=None, help="first last (inclusive); default = params seeds")
    ap.add_argument("--subset", default=None, help="file of UIDs (whitespace separated)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default=None,
                    help="D039 seed-parallel worker tag: write signature_<tag>.json / timing_<tag>.json instead of the shared names")
    ap.add_argument("--allow-provisional", action="store_true",
                    help="SMOKE TESTS ONLY: build faces/neighbours from site_haul.csv if the parquet tables are missing")
    a = ap.parse_args(argv)
    comm = MPI.COMM_WORLD
    rank = comm.Get_rank()
    cfg = inputs.load_config(a.config)
    root = cfg["_root"]
    scen_path = params.find_scenario(Path(__file__).resolve().parent.parent, a.scenario)
    p, scen = params.resolve(a.params, scen_path)
    p_built = params.load_yaml(a.params)  # parameters the derived tables (faces, neighbours) were built with
    d = derived.compute(p)
    paths = inputs.apply_scenario_paths(inputs.model_paths(cfg), scen, p, root)  # D041: per-row sea / faces
    subset = inputs.read_subset(a.subset)
    if subset is None and scen.get("sites") is not None:  # SCENARIOS.md section 18: `sites` = run on these only
        subset = [str(u) for u in (scen["sites"] if isinstance(scen["sites"], list) else [scen["sites"]])]
    sites, crs = inputs.load_sites(paths, subset)
    n_total = len(inputs.load_sites(paths, None)[0]) if subset is not None else len(sites)
    if paths["site_faces"].exists():
        inputs.check_face_table(p, p_built, paths["site_faces"])  # C39-faces (D045)
    # wave 2 (D044): tower-formula base faces / routes / tracks, handover face coordinates, networks, R_m > table
    c = p["cooperation"]
    extras, w2 = {}, {}
    if mech.tower_base(p):
        faces, fcount, moves, fsrc, rhash = mtb.load_faces(p, paths, list(sites["UID"]), need_moves=c["tracks"])
        k = int(p["transport"]["k_quarries"])
        w2["tower_base_faces"] = {"k": k, "sites_with_fewer_than_k_cheapest_land_faces":
                                  {u: n for u, n in sorted(fcount.items()) if n < k}}
        if moves is not None:
            extras["tracks"] = mtb.Tracks(p, moves)
            del moves
    else:
        faces, fsrc = inputs.load_faces(p, paths, list(sites["UID"]), a.allow_provisional,
                                        towers=dict(zip(sites["UID"], sites["TWR_N"])))  # ADD-4 L1
        rhash = {}
        if c["help_mode"] == "handover" or (p.get("switch") or {}).get("lintel") is not None:
            mtb.attach_face_coords(faces, paths)  # 4.2 handover walks; 14.10 helpers walk to the face-0 quarry
    # D058 / spec addendum 3: the near-site rule (ADD-1) uses the site's dry-ground route length, on every face path
    L038 = inputs.site_rails_L038(paths, allow_missing=a.allow_provisional)
    if L038 is not None:
        hashes_rails = params.sha256_file(inputs.site_rails_path(paths))
        for u in sites["UID"]:
            for f in faces[u]:
                f["site_L038"] = L038[u]
        rhash["site_rails_mu038"] = hashes_rails
    if mw3.active(p):  # wave 3 (D049): per-run inputs of the switches (data/inputs/extra/), read once
        extras["w3"] = mw3.W3Static(p, sites, faces, paths, root)
        rhash.update(extras["w3"].hashes)
    ps = {} if paths.get("no_sea") else (inputs.load_people_sea(paths.get("people_sea_csv")) or {})
    extras["people_sea"] = ps
    if c["R_m"] > p_built["cooperation"]["R_m"]:  # C51: pairs beyond the built table from coordinates
        nbrs, nsrc = mtb.coord_neighbours(p, sites, ps), "coordinates_straight_line"
    else:
        nbrs, nsrc = inputs.load_neighbours(p, paths, sites, a.allow_provisional, p_built=p_built)
    if (p.get("networks") or {}).get("on"):
        adj, ninfo, nfiles = mnet.build(p, sites, root)
        extras["net"] = adj
        w2["networks"] = {k: {"spec": v["spec"], "ties": v["ties"]} for k, v in ninfo.items()}
        for f in sorted(nfiles):
            rhash[f"network:{Path(f).name}"] = params.sha256_file(nfiles[f])
    # C37: one index-keyed copy of the neighbour lists, shared by every seed's model (tuples not duplicated)
    uid_to_idx = {u: i for i, u in enumerate(sites["UID"])}
    if nsrc != "coordinates_straight_line":  # C51: coordinate neighbours are already index-keyed views
        nbrs = {u: sorted((uid_to_idx[v], dk, th) for (v, dk, th) in lst) for u, lst in nbrs.items()}
    # OP085 run record (D055): the near-site rule (ADD-1) and the site rule (O1) as applied to this run's faces
    near = sorted(u for u in sites["UID"] if mech.near_site(p, faces[u]))
    rec = {}
    rec["spec_addendum"] = {
        "ADD-1": {"near_site_fixed_face_m": (p.get("addendum") or {}).get("near_site_fixed_face_m"),
                  "rule": "a site whose dry-ground route length (site_rails_mu038.csv L038_m, D058 / addendum 3) <= "
                          "near_site_fixed_face_m always quarries from face 0 (no epsilon / Q / imitation choice of the face)",
                  "streams": "decision stream default_rng([seed, uid_int, 7]) per tower: u_imit, then (u_eps, u_pick) "
                             "for each NON-face dimension in the order req_quarry, req_dress, req_build, relay[, track]; "
                             "the face's two draws are skipped (not drawn), as with cooperation.fixed_quarry_face",
                  "overridden_by_fixed_quarry_face": p["cooperation"].get("fixed_quarry_face") is not None,
                  "n_near_sites": len(near), "n_sites": int(len(sites))}}
    l1 = mech.rails_by_cost(p) and not mech.tower_base(p)
    if not mech.tower_base(p):
        rec["site_rule_O1"] = {"rule": "technique and stone (mass factor, hardness) of every face = the site's rank-0 land "
                                      "face; friction (dry ground / rails) of every land face = the site's rule: " + (
                                          "ADD-4 L1, the cheaper of dry ground and rails on face 0's route (see ADD-4)"
                                          if l1 else
                                          "rails iff the site's dry-ground route length (site_rails_mu038.csv, D058) > "
                                          "long_min_haul_m") + " (PARAMETERS.md 19, 22, 60, 64)",
                              "land_faces_repriced": int(sum(1 for u in sites["UID"] for f in faces[u]
                                                             if f["mode"] == "land" and f.get("face_cls") is not None
                                                             and f["C"] != (f["C01"] if mech.land_mu(p, f["L"]) ==
                                                                            p["transport"]["mu_long"] else f["C038"])))}
    rec["spec_addendum"]["ADD-4"] = add4_record(p, sites, faces, l1)
    hashes = inputs.input_hashes(paths, a.params, fsrc, nsrc, a.subset)
    hashes.update(rhash)
    if params.wave2_sections(scen.get("overrides") or {}):
        hashes["wave2_constants"] = params.sha256_file(params.WAVE2_CONSTANTS)
    if params.wave3_sections(scen.get("overrides") or {}):
        hashes["wave3_constants"] = params.sha256_file(params.WAVE3_CONSTANTS)
    code = params.code_version()  # D086 (OP261)
    sig = params.run_signature(p, scen, hashes, code)
    out = Path(a.out)
    seeds = a.seeds or p["seeds"]["seeds"]
    if rank == 0:
        out.mkdir(parents=True, exist_ok=True)
        (out / (f"signature_{a.tag}.json" if a.tag else "signature.json")).write_text(json.dumps(
            {"run_signature": sig, "code_version": code, "scenario": scen, "inputs": hashes, "params_resolved": p,
             "n_sites": len(sites), "seeds": list(seeds), **({"wave2": w2} if w2 else {}), "op085": rec},
            sort_keys=True, indent=1, default=str))
    timing = {}
    prof_dir = os.environ.get("NURAGHE_PROFILE")  # diagnostics only: cProfile each seed into this folder
    for seed in range(seeds[0], seeds[1] + 1):
        t0 = time.perf_counter()
        if prof_dir:
            import cProfile
            prof = cProfile.Profile()
            prof.enable()
        m = Model(comm, p, d, sites, faces, nbrs, seed, extras)
        m.run()
        if prof_dir:
            prof.disable()
            Path(prof_dir).mkdir(parents=True, exist_ok=True)
            prof.dump_stats(str(Path(prof_dir) / f"seed_{seed:03d}_rank{rank}.prof"))
        res = m.gather_results()
        if rank == 0:
            outputs.write_seed(out, seed, sig, m, res, n_total, {"scenario": scen.get("name", a.scenario)})
            # ADD-7b diagnostic only (not read by any summary): stage tasks with more than one helper
            (out / f"diag_add7b_seed{seed:03d}.json").write_text(json.dumps(m.diag_add7b, indent=1))
        comm.Barrier()
        del m, res  # C37: free this seed's model before the next one is built
        gc.collect()
        timing[seed] = time.perf_counter() - t0
    if rank == 0:
        (out / (f"timing_{a.tag}.json" if a.tag else "timing.json")).write_text(json.dumps({"ranks": comm.Get_size(), "n_sites": len(sites),
                                                      "seconds_per_seed": timing}, indent=1))
    return 0


def add4_record(p, sites, faces, l1):
    """ADD-4 run record (signature.json op085): the rules applied and the L1 counts (sites on rails before = the D058
    threshold rule, after = the cost rule)."""
    ad = p.get("add4") or {}
    r = {"source": "docs/audit/ADD-4_logic_fixes.md (supervisor relay 2026-11-05 13:58; flags 14:16)",
         "flags": {k: bool(ad.get(k)) for k in ("rails_cost_choice", "bedrock_everywhere", "load_per_tonne",
                                                "sea_priced_as_charged")},
         "flags_read_in": {"rails_cost_choice": "mechanisms.rails_by_cost -> inputs.apply_site_rule, mechanisms.rail_lay_mh",
                           "bedrock_everywhere": "mechanisms.quarry_technique (quarry_base_ph, wave3.quarry_ph)",
                           "load_per_tonne": "mechanisms.load_unload_h / load_rate / load_mh (trip_h_land, trip_h_leg, "
                                             "transport_mh, towerbase.transport_mh, wave3._seg and switch hauls)",
                           "sea_priced_as_charged": "mechanisms.transfer_h / sea_load_mh / sea_transport_mh, "
                                                    "inputs.apply_site_rule (leg_rails)"},
         "rail_lay_mh_per_m": ad.get("rail_lay_mh_per_m"), "load_ph_per_t": ad.get("load_ph_per_t"),
         "S3": "population ceiling checked once against the residents of all communities (started or waiting: every "
               "site of the run exists from season 0); ceiling_binding in island.json",
         "S2": "levy budget in levied days per community and season (<= days), checked on the days booked, excess "
               "carried to the next season", "S1": "relay_share_chosen / relay_share_made in island.json",
         "L5": "island_years_p95 in island.json"}
    if l1:
        f0s = [next((f for f in faces[u] if f["mode"] == "land"), None) for u in sites["UID"]]
        f0s = [f for f in f0s if f is not None and "l1_rails" in f]
        sea = [f for u in sites["UID"] for f in faces[u] if f["mode"] == "sea"]
        r["L1"] = {"rule": "per site, once before the run, on face 0's route (its C038 / C01 / L): rails iff expected "
                           "transport MH of all the site's towers (expected crew-trips of the block rule x trip_h_land "
                           "+ loading) on rails (pull f_person_kgf / mu_long, cost C01) + rail_lay_mh_per_m x "
                           "max(L, min_haul_flatm) is "
                           "strictly below dry ground (f_person_kgf / mu_short, C038); applied to every face and leg; "
                           "laying booked to transport, rail_lay_mh_per_m x max(L, min_haul_flatm) / TWR_N per tower",
                   "rail_lay_mh_per_m": ad.get("rail_lay_mh_per_m"),
                   "n_sites": len(f0s),
                   "n_sites_rails_before": int(sum(bool(f["l1_rails_threshold"]) for f in f0s)),
                   "n_sites_rails_after": int(sum(bool(f["l1_rails"]) for f in f0s)),
                   "n_sites_to_rails": int(sum(bool(f["l1_rails"]) and not f["l1_rails_threshold"] for f in f0s)),
                   "n_sites_to_dry": int(sum(not f["l1_rails"] and bool(f["l1_rails_threshold"]) for f in f0s)),
                   "L4_sea_faces": len(sea),
                   "L4_sea_land_legs_on_rails": int(sum(sum(f.get("leg_rails") or ()) for f in sea)),
                   "L4_note": "sea land legs take the site's rails rule only where the sea table gives the leg's mu-0.1 "
                              "cost (inputs.SEA_RAILS_COLS); otherwise dry-ground crews (PARAMETERS.md 141)"}
    return r


if __name__ == "__main__":
    # B001 follow-up: an exception on one rank must end the whole MPI job instead of leaving
    # the other ranks spinning in a collective. Print the traceback, then abort every rank.
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        import traceback
        from mpi4py import MPI
        traceback.print_exc()
        sys.stderr.flush()
        MPI.COMM_WORLD.Abort(1)
