"""Fetch a base census sample (500 rows) from FMCSA Socrata -> data/census_500.json."""
import json, os, urllib.request

DATA = os.environ.get("CC_DATA_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data"))
os.makedirs(DATA, exist_ok=True)

url = "https://data.transportation.gov/resource/az4n-8mr2.json?$limit=500"
with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=90) as r:
    rows = json.loads(r.read().decode("utf-8"))

with open(os.path.join(DATA, "census_500.json"), "w", encoding="utf-8") as f:
    json.dump(rows, f)
print(f"wrote census_500.json ({len(rows)} rows) to {DATA}")
