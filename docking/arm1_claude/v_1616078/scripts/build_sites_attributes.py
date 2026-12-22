"""Join cached Nurnet's data (GeoPortal) get_site records onto the supplied site file by UID.
Site set and locations come only from data/nurnet_nuraghi_7167.gpkg (unchanged)."""
import csv, json, os, sqlite3, unicodedata, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data/raw/nurnet_sites")
OUT = os.path.join(ROOT, "data/processed/sites_attributes.csv")

def norm(s):
    if s is None:
        return ""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()

def cmp(a, b):
    if a is None or b is None:
        return "missing"
    if str(a) == str(b):
        return "exact"
    return "normalised" if norm(a) == norm(b) else "mismatch"

rows = sqlite3.connect(os.path.join(ROOT, "data/nurnet_nuraghi_7167.gpkg")).execute(
    "select UID, NAME, TYPE, COMUNE, PROVINCIA from sites order by fid").fetchall()
cols = ["UID", "resolved", "gpkg_NAME", "geoportal_name", "name_match", "gpkg_TYPE",
        "typology_canonical", "typology_raw", "type_match", "gpkg_COMUNE", "geoportal_comune",
        "comune_match", "description", "material_raw", "lithology", "altitudine",
        "source_dataset", "source_id"]
with open(OUT, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=cols)
    w.writeheader()
    for uid, name, typ, com, prov in rows:
        p = os.path.join(RAW, f"{uid}.json")
        r = json.load(open(p)) if os.path.exists(p) else None
        d = {"UID": uid, "resolved": r is not None, "gpkg_NAME": name, "gpkg_TYPE": typ, "gpkg_COMUNE": com}
        if r:
            d.update({"geoportal_name": r.get("name"), "name_match": cmp(name, r.get("name")),
                      "typology_canonical": r.get("typology_canonical"), "typology_raw": r.get("typology_raw"),
                      "type_match": cmp(typ, r.get("typology_canonical")),
                      "geoportal_comune": r.get("comune"), "comune_match": cmp(com, r.get("comune")),
                      "description": r.get("description"), "material_raw": r.get("material"),
                      "lithology": r.get("lithology"), "altitudine": r.get("altitudine"),
                      "source_dataset": r.get("source_dataset"), "source_id": r.get("source_id")})
        else:
            d.update({"name_match": "unresolved", "type_match": "unresolved", "comune_match": "unresolved"})
        w.writerow(d)
print("wrote", len(rows), "rows to", OUT)
