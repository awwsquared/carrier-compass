"""
Carrier Compass — census ingestion proof-of-concept.

Proves the medallion pipeline end-to-end on REAL FMCSA data:
    raw JSON  ->  bronze (immutable, append-only, + provenance)  ->  silver (typed carrier)  ->  query

Deliberately uses only the Python standard library + SQLite so it runs anywhere.
This is a teaching PoC, not production code, but every concept here maps 1:1 to the
design in docs/03-schema.md (provenance, idempotency, schema validation, bronze/silver).

Run:  python pipeline/ingest_census_poc.py
Re-run to prove idempotency (the second load is skipped by checksum).
"""

import hashlib
import json
import os
import sqlite3
from datetime import date, datetime

# --- config -----------------------------------------------------------------
SCRATCH = os.environ.get(
    "CC_DATA_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"),
)
RAW_FILE = os.path.join(SCRATCH, "census_500.json")   # sample already pulled from Socrata
DB_FILE = os.path.join(SCRATCH, "carrier_compass_poc.db")
SOURCE_URI = "https://data.transportation.gov/resource/az4n-8mr2.json"
SOURCE_SYSTEM = "mcmis_census"
SCHEMA_VERSION = "census_socrata_2026"

# Columns we depend on downstream. If any are missing, we QUARANTINE (don't ingest garbage).
REQUIRED_COLUMNS = {"dot_number", "legal_name", "status_code"}

# --- tiny typed-parsing helpers (Socrata gives everything as strings, omits nulls) ---
def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None

def to_date(v):
    # FMCSA dates arrive as 'YYYYMMDD' strings, sometimes with a time suffix or empty.
    if not v:
        return None
    s = str(v)[:8]
    try:
        return datetime.strptime(s, "%Y%m%d").date().isoformat()
    except ValueError:
        return None

STATUS_MAP = {"A": "active", "I": "inactive"}

def mc_docket(row):
    p, n = row.get("docket1prefix"), row.get("docket1")
    return f"{p}-{n}" if p and n else None


# --- schema -----------------------------------------------------------------
DDL = """
create table if not exists source_snapshot (
    snapshot_id    integer primary key autoincrement,
    source_system  text not null,
    snapshot_date  text not null,
    schema_version text not null,
    source_uri     text,
    file_checksum  text not null,
    row_count      integer,
    status         text not null,
    ingested_at    text not null,
    unique (source_system, file_checksum)
);
create table if not exists bronze_census (
    snapshot_id integer not null references source_snapshot(snapshot_id),
    dot_number  text,
    raw_json    text not null
);
create table if not exists carrier (              -- silver: typed, renamed, current-state PoC
    usdot                integer primary key,
    legal_name           text,
    dba_name             text,
    status               text,
    phy_city             text,
    phy_state            text,
    phy_zip              text,
    power_units          integer,
    total_drivers        integer,
    fleetsize            integer,
    mc_docket            text,
    hm_flag              text,
    prior_revoke_flag    text,
    prior_revoke_dot     integer,                 -- reincarnation link, straight from the source
    safety_rating        text,
    safety_rating_date   text,
    mcs150_date          text,                    -- freshness signal for self-reported fields
    source_snapshot_id   integer references source_snapshot(snapshot_id)
);
"""


def main():
    with open(RAW_FILE, "rb") as fh:
        raw_bytes = fh.read()
    rows = json.loads(raw_bytes)
    checksum = hashlib.sha256(raw_bytes).hexdigest()

    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    conn.executescript(DDL)

    # --- idempotency: same file (by checksum) already loaded? skip. --------------
    existing = conn.execute(
        "select snapshot_id from source_snapshot where source_system=? and file_checksum=?",
        (SOURCE_SYSTEM, checksum),
    ).fetchone()
    if existing:
        print(f"[idempotent] snapshot {existing['snapshot_id']} already loaded "
              f"(checksum {checksum[:12]}…). Skipping.")
        _report(conn)
        conn.close()
        return

    # --- schema validation: quarantine on missing required columns --------------
    present = set(rows[0].keys()) if rows else set()
    missing = REQUIRED_COLUMNS - present
    status = "quarantined" if missing else "active"

    cur = conn.execute(
        "insert into source_snapshot "
        "(source_system, snapshot_date, schema_version, source_uri, file_checksum, "
        " row_count, status, ingested_at) values (?,?,?,?,?,?,?,?)",
        (SOURCE_SYSTEM, date.today().isoformat(), SCHEMA_VERSION, SOURCE_URI,
         checksum, len(rows), status, datetime.now().isoformat(timespec="seconds")),
    )
    snapshot_id = cur.lastrowid

    if missing:
        conn.commit()
        print(f"[QUARANTINE] snapshot {snapshot_id} missing required columns: {missing}. "
              f"Bronze/silver NOT loaded.")
        conn.close()
        return

    # --- bronze: land raw rows untouched, tagged with provenance ----------------
    conn.executemany(
        "insert into bronze_census (snapshot_id, dot_number, raw_json) values (?,?,?)",
        [(snapshot_id, r.get("dot_number"), json.dumps(r)) for r in rows],
    )

    # --- silver: typed / renamed / parsed transform -----------------------------
    silver = []
    for r in rows:
        silver.append((
            to_int(r.get("dot_number")),
            r.get("legal_name"),
            r.get("dba_name"),
            STATUS_MAP.get(r.get("status_code"), r.get("status_code")),
            r.get("phy_city"), r.get("phy_state"), r.get("phy_zip"),
            to_int(r.get("power_units")),
            to_int(r.get("total_drivers")),
            to_int(r.get("fleetsize")),
            mc_docket(r),
            r.get("hm_ind"),
            r.get("prior_revoke_flag"),
            to_int(r.get("prior_revoke_dot_number")),
            r.get("safety_rating"),
            to_date(r.get("safety_rating_date")),
            to_date(r.get("mcs150_date")),
            snapshot_id,
        ))
    conn.executemany(
        "insert or replace into carrier values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", silver
    )
    conn.commit()
    print(f"[ok] snapshot {snapshot_id}: landed {len(rows)} bronze rows, "
          f"transformed {len(silver)} carriers (checksum {checksum[:12]}…).")
    _report(conn)
    conn.close()


def _report(conn):
    print("\n--- PROOF QUERIES -------------------------------------------------")
    n = conn.execute("select count(*) c from carrier").fetchone()["c"]
    print(f"carriers in silver: {n}")

    print("\ntop 5 states by carrier count:")
    for row in conn.execute(
        "select phy_state, count(*) c from carrier group by phy_state "
        "order by c desc limit 5"
    ):
        print(f"  {row['phy_state']}: {row['c']}")

    print("\nreincarnation signal (prior_revoke_flag = 'Y'):")
    rev = conn.execute(
        "select usdot, legal_name, prior_revoke_dot from carrier "
        "where prior_revoke_flag='Y' limit 5"
    ).fetchall()
    if rev:
        for row in rev:
            print(f"  USDOT {row['usdot']} {row['legal_name']} <- prior revoked DOT {row['prior_revoke_dot']}")
    else:
        print("  (none in this sample)")

    print("\nself-reported freshness (mcs150_date span):")
    span = conn.execute(
        "select min(mcs150_date) lo, max(mcs150_date) hi, "
        "sum(case when mcs150_date is null then 1 else 0 end) nulls from carrier"
    ).fetchone()
    print(f"  min={span['lo']}  max={span['hi']}  missing={span['nulls']}")

    print("\nsample carrier profile (first active carrier with drivers):")
    c = conn.execute(
        "select * from carrier where status='active' and total_drivers>0 "
        "order by total_drivers desc limit 1"
    ).fetchone()
    if c:
        for k in ("usdot", "legal_name", "phy_state", "power_units", "total_drivers",
                  "mc_docket", "safety_rating", "mcs150_date"):
            print(f"  {k:18}= {c[k]}")
    print("------------------------------------------------------------------")


if __name__ == "__main__":
    main()
