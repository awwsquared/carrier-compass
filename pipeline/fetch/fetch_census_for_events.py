"""Fetch census rows for carriers that appear in our inspection sample, so the profile mart joins."""
import json, os, urllib.parse, urllib.request

SP = os.environ.get("CC_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data"))
CENSUS = "az4n-8mr2"

def soda(params):
    url = f"https://data.transportation.gov/resource/{CENSUS}.json?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))

# distinct usdots from both event samples
usdots = []
seen = set()
for fn in ("insp_multi.json", "insp_sample.json"):
    for r in json.load(open(os.path.join(SP, fn), encoding="utf-8")):
        u = r.get("dot_number")
        if u and u not in seen:
            seen.add(u); usdots.append(u)
usdots = usdots[:400]
print("event usdots to enrich:", len(usdots))

rows, got = [], set()
for i in range(0, len(usdots), 100):
    chunk = usdots[i:i+100]
    inlist = ",".join(f"'{u}'" for u in chunk)
    res = soda({"$where": f"dot_number in ({inlist})", "$limit": 200})
    for r in res:
        if r.get("dot_number") not in got:
            got.add(r.get("dot_number")); rows.append(r)
    print(f"  chunk {i//100+1}: matched {len(res)}")

with open(os.path.join(SP, "census_events.json"), "w", encoding="utf-8") as f:
    json.dump(rows, f)
print("census rows fetched for event carriers:", len(rows))
