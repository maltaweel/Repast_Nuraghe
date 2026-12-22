"""Wave 2 (D044): pre-existing networks, SCENARIOS.md section 7. Groups, hubs and small-world ties are read from
data/inputs/extra/ (never recomputed); the other shapes follow by the section-7 rules."""
import math

import numpy as np
import pandas as pd
import pytest

from conftest import ROOT
from wave2_helpers import build_tb_model

from model import inputs, params
from model import networks as N

NET = params.load_yaml(params.WAVE2_CONSTANTS)["networks"]


@pytest.fixture(scope="module")
def island():
    sites, _ = inputs.load_sites(inputs.model_paths(inputs.load_config(ROOT / "config.yaml")))
    return sites


def _deg(ties, n):
    d = np.zeros(n, dtype=int)
    for a, b in ties:
        d[a] += 1
        d[b] += 1
    return d


@pytest.mark.parametrize("g", ["G3_canton", "G5", "G20_system", "G50", "G133_tribe"])
def test_kmesh4_is_the_smallworld_base(island, g):
    """Every non-rewired tie of the provided small-world list is a kmesh4 tie; the kmesh4 ties not in the list
    are the rewired ones (plus the duplicates a rewiring collapsed)."""
    idx = {u: i for i, u in enumerate(island["UID"])}
    k4 = N.ties_for_spec({"groups": g, "shape": "kmesh4"}, island, ROOT, NET, {})
    sw = pd.read_csv(ROOT / f"data/inputs/extra/network_ties_{g}_smallworld.csv")
    nonrw = {(min(idx[a], idx[b]), max(idx[a], idx[b])) for a, b, r in zip(sw.UID_A, sw.UID_B, sw.rewired) if not r}
    assert nonrw <= k4
    assert len(k4) - len(nonrw) - int(sw.rewired.sum()) == len(k4) - len(sw)
    swt = N.ties_for_spec({"groups": g, "shape": "smallworld"}, island, ROOT, NET, {})
    assert len(swt) == len(sw)


@pytest.mark.parametrize("g", ["G3_canton", "G5", "G20_system", "G50"])
def test_hub_rule_matches_file(island, g):
    idx = {u: i for i, u in enumerate(island["UID"])}
    gt = pd.read_csv(ROOT / f"data/inputs/extra/network_groups_{g}.csv")
    x, y, t = island["x"].to_numpy(), island["y"].to_numpy(), island["TWR_N"].to_numpy()
    for _gl, sub in gt.groupby("group"):
        mem = [idx[u] for u in sub.UID]
        assert [idx[u] for u in sub.UID[sub.hub == 1]] == [N.hub_of(mem, t, x, y)]
    hub = N.ties_for_spec({"groups": g, "shape": "hub"}, island, ROOT, NET, {})
    assert len(hub) == len(gt) - gt.group.nunique()  # a star per group


def test_shapes_chain_complete_g133_hub(island):
    n = len(island)
    gt = pd.read_csv(ROOT / "data/inputs/extra/network_groups_G20_system.csv")
    sizes = gt.groupby("group").size()
    chain = N.ties_for_spec({"groups": "G20_system", "shape": "chain"}, island, ROOT, NET, {})
    assert len(chain) == int((sizes - 1).sum()) and _deg(chain, n).max() <= 2  # one path per group
    comp = N.ties_for_spec({"groups": "G20_system", "shape": "complete"}, island, ROOT, NET, {})
    assert len(comp) == int((sizes * (sizes - 1) // 2).sum())
    k8 = N.ties_for_spec({"groups": "G20_system", "shape": "kmesh8"}, island, ROOT, NET, {})
    assert _deg(k8, n).min() >= min(8, int(sizes.min()) - 1)
    t = pd.read_csv(ROOT / "data/inputs/extra/network_groups_G133_tribe.csv")
    hub = N.ties_for_spec({"groups": "G133_tribe", "shape": "hub"}, island, ROOT, NET, {})
    n_cant = t.groupby(["group", "canton_group"]).ngroups
    assert len(hub) == (len(t) - n_cant) + (n_cant - t.group.nunique())  # canton stars + tribe hub to canton hubs


def test_partners_region_seed_from(island):
    n = len(island)
    p2 = N.ties_for_spec({"partners": 2}, island, ROOT, NET, {})
    assert _deg(p2, n).min() >= 2
    y = island["y"].to_numpy()
    q1, q2 = np.quantile(y, [1 / 3, 2 / 3])
    north = N.ties_for_spec({"groups": "G20_system", "shape": "kmesh4", "region": "north"}, island, ROOT, NET, {})
    assert north and all(y[a] >= q2 and y[b] >= q2 for a, b in north)
    dense = N.region_mask("dense", island["x"].to_numpy(), y, NET)
    assert 0 < dense.sum() < n
    files = {}
    N.ties_for_spec({"groups": "G20_system", "shape": "kmesh4", "seed_from": "on_outcrop"}, island, ROOT, NET, files)
    assert any("seed_on_outcrop" in f for f in files)
    assert N.ties_for_spec(None, island, ROOT, NET, {}) == set()


def test_bfs_reach_and_broker():
    adj = ((1,), (0, 2, 3), (1, 4), (1,), (2,))
    h = N.bfs(adj, 0, 3)
    assert h == {1: (1, 0), 2: (2, 1), 3: (2, 1), 4: (3, 2)}
    assert set(N.bfs(adj, 0, 1)) == {1}
    assert 4 not in N.bfs(adj, 0, 3, removed={(2, 4)})
    p = {"networks": {"broker_people": 1}, "transport": {"return_walk_ms": 1.39}}
    x, y = np.array([0.0, 1000.0, 3000.0]), np.zeros(3)
    assert math.isclose(N.broker_mh(p, [0, 1, 2], x, y), 2 * 2000 / 1.39 / 3600)


def _net_model(fixture_cfg, **ov):
    from model.networks import build
    from wave2_helpers import tb_params
    overrides = {"networks.on": True, "networks.all.partners": 2, "cooperation.trust": False,
                 "cooperation.specialisation": False, "time.start_rate": 1.0}
    overrides.update(ov)
    p = tb_params(overrides)
    sites, _ = inputs.load_sites(inputs.model_paths(inputs.load_config(fixture_cfg)))
    adj, info, _f = build(p, sites, ROOT)
    m, p, d, _ = build_tb_model(fixture_cfg, seed=4, overrides=overrides, net=adj)
    return m, adj


def test_requests_only_along_ties_with_p_tie(fixture_cfg):
    m, adj = _net_model(fixture_cfg)
    m.run()
    rows, edges, trust = m.gather_results()
    assert edges and all(e[0] in adj["stone"][e[1]] for e in edges)  # helper is a tie of the owner
    assert all(v == 0.5 for (_a, _b, v) in trust)  # no trust update on ties
    a = m.agents[0]
    a.reserved, a.status = 0.0, 1
    st = a.rng.bit_generator.state
    acc, busy = a.consider(1, 3.0, (1, 50, 0, 0, 0, 1e6, -1, None, (), False), 1)
    r = np.random.default_rng()
    r.bit_generator.state = st
    assert acc == (r.random() < 0.9) and not busy  # backlog does not enter: p_tie only


def test_tie_loss_and_reach(fixture_cfg):
    m, adj = _net_model(fixture_cfg, **{"networks.tie_loss_refusals": 2, "networks.reach": 2})
    m.run()
    w = m.world
    assert all(n >= 0 for n in w.refusals.values())
    for (i, j), n in w.refusals.items():
        if n >= 2:
            assert (min(i, j), max(i, j)) in w.removed


def test_none_means_no_help(fixture_cfg):
    from model.networks import build
    from wave2_helpers import tb_params
    ov = {"networks.on": True, "networks.all": None, "cooperation.trust": False, "time.start_rate": 1.0}
    sites, _ = inputs.load_sites(inputs.model_paths(inputs.load_config(fixture_cfg)))
    adj, info, _f = build(tb_params(ov), sites, ROOT)
    m, p, d, _ = build_tb_model(fixture_cfg, seed=4, overrides=ov, net=adj)
    m.run()
    rows, edges, trust = m.gather_results()
    assert not edges and info["stone"]["ties"] == 0


def test_d7_tie_candidates_then_trust(fixture_cfg):
    m, adj = _net_model(fixture_cfg, **{"cooperation.trust": True})
    for i, a in m.agents.items():
        a.activate(0)
        m._active.add(i)
    snap = m.snapshot()
    m.world.snap = snap
    for a in m.agents.values():
        a.start_tower(snap)
    snap = m.snapshot()
    m.world.snap = snap
    a = next(a for a in m.agents.values() if a.tasks and a.tasks[0].stage == "quarry" and len(a.neighbours) > 4)
    a.req = (1, 1, 1)
    a.plan_requests(snap)
    from wave2_helpers import asks
    req = asks(a, snap, 0)
    kinds = [r[2] for r in req]
    assert kinds == sorted(kinds, reverse=True) and len(req) <= 3  # ties (1) first, then R_m (0)
    ties = [r[0] for r in req if r[2] == 1]
    assert all(j in adj["stone"][a.idx] for j in ties)
