"""Fetch full records from Nurnet's data (GeoPortal) via `nurnet db get_site` for every UID
in data/nurnet_nuraghi_7167.gpkg. Caches raw JSON per UID; resumable."""
import json, os, sqlite3, subprocess, time, datetime
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.environ.get("NURNET_CLI", "nurnet")
RAW = os.path.join(ROOT, "data/raw/nurnet_sites")
LOG = os.path.join(ROOT, "data/raw/nurnet_sites_fetch_log.json")
os.makedirs(RAW, exist_ok=True)

uids = [r[0] for r in sqlite3.connect(os.path.join(ROOT, "data/nurnet_nuraghi_7167.gpkg"))
        .execute("select UID from sites order by fid")]

def fetch(uid):
    path = os.path.join(RAW, f"{uid}.json")
    if os.path.exists(path):
        return uid, "cached", None
    last = None
    for attempt in range(5):
        try:
            p = subprocess.run([CLI, "db", "get_site", json.dumps({"uid": uid})],
                               capture_output=True, text=True, timeout=60)
            out = (p.stdout or "").strip()
            if p.returncode == 0 and out.startswith("{"):
                rec = json.loads(out)
                tmp = path + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(rec, f, ensure_ascii=False, indent=1)
                os.replace(tmp, path)
                return uid, "fetched", None
            last = (out + " " + (p.stderr or "")).strip()[:300]
            if "no site with uid" in last:
                return uid, "not_found", last  # permanent, no retry
        except Exception as e:
            last = repr(e)[:300]
        time.sleep(2 ** attempt)
    return uid, "failed", last

started = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
res = {}
with ThreadPoolExecutor(max_workers=6) as ex:
    for i, (uid, status, err) in enumerate(ex.map(fetch, uids), 1):
        res[uid] = (status, err)
        if i % 500 == 0:
            print(i, flush=True)
finished = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
prev = json.load(open(LOG)) if os.path.exists(LOG) else {"runs": []}
prev["runs"].append({"started_utc": started, "finished_utc": finished,
                     "counts": {s: sum(1 for v in res.values() if v[0] == s) for s in {v[0] for v in res.values()}}})
prev["unresolved"] = {u: {"status": s, "error": e} for u, (s, e) in res.items() if s in ("not_found", "failed")}
json.dump(prev, open(LOG, "w"), indent=1)
print(prev["runs"][-1], "unresolved:", len(prev["unresolved"]))
