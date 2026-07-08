"""Fetch crashes (SMS Input - Crash, 4wxs-vbns) for carriers in our sample."""
import json, os, urllib.parse, urllib.request

SP = os.environ.get("CC_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data"))
DS = "4wxs-vbns"

def soda(params):
    url = f"https://data.transportation.gov/resource/{DS}.json?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))

# distinct usdots from event samples (same 400 we enriched census for)
usdots, seen = [], set()
for fn in ("insp_multi.json", "insp_sample.json"):
    for r in json.load(open(os.path.join(SP, fn), encoding="utf-8")):
        u = r.get("dot_number")
        if u and u not in seen:
            seen.add(u); usdots.append(u)
usdots = usdots[:400]

rows, got = [], set()
for i in range(0, len(usdots), 80):
    inlist = ",".join(f"'{u}'" for u in usdots[i:i+80])
    res = soda({"$where": f"dot_number in ({inlist})", "$limit": 2000})
    for r in res:
        key = (r.get("report_number"), r.get("report_seq_no"))
        if key not in got:
            got.add(key); rows.append(r)
    print(f"  chunk {i//80+1}: +{len(res)}")

with open(os.path.join(SP, "crash_events.json"), "w", encoding="utf-8") as f:
    json.dump(rows, f)
print("crashes fetched:", len(rows))
if rows:
    print("keys:", sorted(rows[0].keys()))
    for r in rows[:3]:
        print({k: r.get(k) for k in ("report_number","report_seq_no","dot_number","report_date",
               "fatalities","injuries","tow_away","not_preventable")})