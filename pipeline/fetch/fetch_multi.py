"""Fetch inspections across several months so partition pruning is provable."""
import json, os, urllib.parse, urllib.request

SP = os.environ.get("CC_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data"))
DS = "fx4q-ay7w"
MONTHS = ["202401", "202406", "202501", "202506", "202601", "202606"]

def soda(params):
    url = f"https://data.transportation.gov/resource/{DS}.json?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))

all_rows, seen = [], set()
for m in MONTHS:
    try:
        rows = soda({"$where": f"insp_date like '{m}%'", "$limit": 250})
    except Exception as e:
        print(m, "ERROR", e); continue
    kept = 0
    for r in rows:
        iid = r.get("inspection_id")
        if iid and iid not in seen:
            seen.add(iid); all_rows.append(r); kept += 1
    print(f"{m}: fetched {len(rows)}, kept {kept}")

with open(os.path.join(SP, "insp_multi.json"), "w", encoding="utf-8") as f:
    json.dump(all_rows, f)
months = sorted({(r.get("insp_date") or "")[:6] for r in all_rows})
print("TOTAL", len(all_rows), "across months", months)
