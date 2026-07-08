"""Find major named carriers in the census + pull their crashes, for the exposure-normalization work."""
import json, os, urllib.parse, urllib.request

SP = os.environ.get("CC_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data"))
CENSUS, CRASH = "az4n-8mr2", "4wxs-vbns"

def soda(ds, params):
    url = f"https://data.transportation.gov/resource/{ds}.json?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))

def to_int(v):
    try: return int(v)
    except (TypeError, ValueError): return 0

MAJORS = {
    "Amazon": ["AMAZON LOGISTICS", "AMAZON.COM"],
    "Walmart": ["WAL-MART TRANSPORTATION", "WALMART TRANSPORTATION"],
    "Target": ["TARGET CORP"],
    "TMC": ["TMC TRANSPORTATION"],
    "Maverick": ["MAVERICK TRANSPORTATION", "MAVERICK USA"],
    "Crete": ["CRETE CARRIER"],
    "Knight": ["KNIGHT TRANSPORTATION"],
    "Heartland": ["HEARTLAND EXPRESS"],
    "Covenant": ["COVENANT TRANSPORT"],
    "Marten": ["MARTEN TRANSPORT"],
    "CR England": ["C R ENGLAND", "CR ENGLAND"],
    "Roehl": ["ROEHL TRANSPORT"],
    "Estes": ["ESTES EXPRESS"],
    "Saia": ["SAIA MOTOR", "SAIA INC"],
    "XPO": ["XPO LOGISTICS", "XPO INC"],
    "FedEx": ["FEDEX FREIGHT", "FEDEX GROUND"],
    "UPS": ["UNITED PARCEL SERVICE"],
    "Dollar General": ["DOLLAR GENERAL"],
    "Sysco": ["SYSCO"],
}

selected, seen = [], set()
for label, patterns in MAJORS.items():
    cands = []
    for pat in patterns:
        try:
            rows = soda(CENSUS, {"$where": f"legal_name like '%{pat}%'", "$limit": 50})
        except Exception as e:
            print(f"  {label}/{pat}: ERR {e}"); continue
        cands += rows
    # pick the two largest by power units
    cands.sort(key=lambda r: to_int(r.get("power_units")), reverse=True)
    picks = [c for c in cands if to_int(c.get("power_units")) > 0][:2]
    for c in picks:
        u = c.get("dot_number")
        if u and u not in seen:
            seen.add(u); selected.append(c)
            print(f"  {label:14} USDOT {u:>8}  PU={to_int(c.get('power_units')):>6}  {c.get('legal_name')}")

with open(os.path.join(SP, "census_majors.json"), "w", encoding="utf-8") as f:
    json.dump(selected, f)
print(f"\nselected {len(selected)} major carriers")

# crashes for those carriers (small chunks + high limit = complete per carrier)
usdots = [c["dot_number"] for c in selected]
crashes, ck = [], set()
for i in range(0, len(usdots), 20):
    inlist = ",".join(f"'{u}'" for u in usdots[i:i+20])
    res = soda(CRASH, {"$where": f"dot_number in ({inlist})", "$limit": 50000})
    for r in res:
        key = (r.get("report_number"), r.get("report_seq_no"))
        if key not in ck:
            ck.add(key); crashes.append(r)
with open(os.path.join(SP, "crash_majors.json"), "w", encoding="utf-8") as f:
    json.dump(crashes, f)
print(f"crashes fetched for majors: {len(crashes)}")
