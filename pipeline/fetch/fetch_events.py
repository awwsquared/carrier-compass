"""Fetch a coherent inspection+violation sample from FMCSA Socrata for the event PoC."""
import json, os, urllib.parse, urllib.request

SP = os.environ.get("CC_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data"))
INSP_ID = "fx4q-ay7w"
VIOL_ID = "876r-jsdb"

def soda(dataset, params):
    url = f"https://data.transportation.gov/resource/{dataset}.json?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))

# 1) recent inspections; filter to those with violations in Python (fields are text)
raw = soda(INSP_ID, {"$order": "insp_date DESC", "$limit": 600})
insp = [r for r in raw if (r.get("viol_total") or "0") != "0"][:300]
with open(os.path.join(SP, "insp_sample.json"), "w", encoding="utf-8") as f:
    json.dump(insp, f)
ids = [r["inspection_id"] for r in insp if r.get("inspection_id")]
print("inspections fetched:", len(insp), " with ids:", len(ids))
print("sample inspection keys present:", sorted(insp[0].keys()))

# 2) the violation rows belonging to those inspections
id_list = ",".join(f"'{i}'" for i in ids[:200])
viol = soda(VIOL_ID, {"$where": f"inspection_id in ({id_list})", "$limit": 5000})
with open(os.path.join(SP, "viol_sample.json"), "w", encoding="utf-8") as f:
    json.dump(viol, f)
print("violations fetched for those inspections:", len(viol))
if viol:
    print("sample violation keys present:", sorted(viol[0].keys()))
    print("sample violation:", {k: viol[0].get(k) for k in ("inspection_id","insp_violation_id","viol_code","viol_desc","out_of_service_indicator","change_date")})

# quick join check
insp_ids = {r["inspection_id"] for r in insp}
matched = sum(1 for v in viol if v.get("inspection_id") in insp_ids)
print(f"join check: {matched}/{len(viol)} violation rows match a fetched inspection")
