"""
Carrier Compass — event ingestion proof-of-concept (inspections + violations).

Proves the parts the census PoC could not, because events behave differently from snapshots:

  1. Parent/child integrity  — violations FK to inspections (proven join on real data).
  2. Natural-key UPSERT       — re-ingesting an event updates in place, never duplicates.
  3. Correction-wins guard    — an update only applies if its change_date is NEWER than what we
                                have (late-arriving state corrections; older/replayed data is ignored).
  4. Date "partitioning"      — a YYYY-MM key + index stands in for what becomes native
                                PARTITION BY RANGE(insp_date) in Postgres; we show index pruning.
  5. code_system versioning   — every violation carries the taxonomy era so 2026-boundary trends
                                don't silently mix code systems.

Std-lib + SQLite only. Reads samples pulled from FMCSA Socrata:
  inspections: fx4q-ay7w (Vehicle Inspection File)
  violations : 876r-jsdb (Vehicle Inspections and Violations)

Run:  python pipeline/ingest_events_poc.py   (re-run to see file-level idempotency)
"""

import hashlib
import json
import os
import sqlite3
from datetime import date, datetime

SCRATCH = os.environ.get(
    "CC_DATA_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"),
)
INSP_FILE = os.path.join(SCRATCH, "insp_sample.json")
VIOL_FILE = os.path.join(SCRATCH, "viol_sample.json")
DB_FILE = os.path.join(SCRATCH, "carrier_compass_events_poc.db")

# --- parsing helpers (Socrata: all text, nulls omitted) ---------------------
def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None

def to_date(v):
    if not v:
        return None
    try:
        return datetime.strptime(str(v)[:8], "%Y%m%d").date().isoformat()
    except ValueError:
        return None

def to_ts(v):
    # 'YYYYMMDD HHMM' -> comparable 'YYYYMMDDHHMM' (lexicographic == chronological)
    if not v:
        return None
    s = str(v).replace(" ", "")
    return (s + "0000")[:12] if s[:8].isdigit() else None

def ym(iso_date):
    return iso_date[:7] if iso_date else None

# code_system tagging: mechanism proof. Real rule comes from the 2026 crosswalk;
# here we stamp the current era so downstream trends can segment by taxonomy.
def code_system_for(viol_code, viol_date_iso):
    return "fmcsa_current"

DDL = """
create table if not exists source_snapshot (
    snapshot_id integer primary key autoincrement,
    source_system text not null, snapshot_date text not null, schema_version text not null,
    source_uri text, file_checksum text not null, row_count integer,
    status text not null, ingested_at text not null,
    unique (source_system, file_checksum)
);
create table if not exists bronze_inspection (snapshot_id integer, inspection_id text, raw_json text not null);
create table if not exists bronze_violation  (snapshot_id integer, insp_violation_id text, raw_json text not null);

create table if not exists inspection (
    inspection_id integer primary key,
    usdot integer, insp_date text, insp_ym text, report_state text, insp_level integer,
    viol_total integer, oos_total integer, driver_oos_total integer, vehicle_oos_total integer,
    change_ts text, source_snapshot_id integer
);
create index if not exists inspection_ym_idx on inspection(insp_ym);
create index if not exists inspection_usdot_idx on inspection(usdot, insp_date);

create table if not exists violation (
    insp_violation_id integer primary key,
    inspection_id integer, usdot integer, viol_date text, viol_ym text,
    viol_code text, code_system text, category_id integer, is_oos integer,
    change_ts text, source_snapshot_id integer
);
create index if not exists violation_insp_idx on violation(inspection_id);
create index if not exists violation_ym_idx on violation(viol_ym);
"""

INSP_REQUIRED = {"inspection_id", "dot_number", "insp_date"}
VIOL_REQUIRED = {"insp_violation_id", "inspection_id", "viol_code"}

INSP_UPSERT = """
insert into inspection values (:inspection_id,:usdot,:insp_date,:insp_ym,:report_state,:insp_level,
    :viol_total,:oos_total,:driver_oos_total,:vehicle_oos_total,:change_ts,:snap)
on conflict(inspection_id) do update set
    usdot=excluded.usdot, insp_date=excluded.insp_date, insp_ym=excluded.insp_ym,
    report_state=excluded.report_state, insp_level=excluded.insp_level,
    viol_total=excluded.viol_total, oos_total=excluded.oos_total,
    driver_oos_total=excluded.driver_oos_total, vehicle_oos_total=excluded.vehicle_oos_total,
    change_ts=excluded.change_ts, source_snapshot_id=excluded.source_snapshot_id
where excluded.change_ts > inspection.change_ts        -- CORRECTION-WINS: only if newer
"""

VIOL_UPSERT = """
insert into violation values (:insp_violation_id,:inspection_id,:usdot,:viol_date,:viol_ym,
    :viol_code,:code_system,:category_id,:is_oos,:change_ts,:snap)
on conflict(insp_violation_id) do update set
    inspection_id=excluded.inspection_id, usdot=excluded.usdot, viol_date=excluded.viol_date,
    viol_ym=excluded.viol_ym, viol_code=excluded.viol_code, code_system=excluded.code_system,
    category_id=excluded.category_id, is_oos=excluded.is_oos,
    change_ts=excluded.change_ts, source_snapshot_id=excluded.source_snapshot_id
where excluded.change_ts > violation.change_ts
"""


def register_snapshot(conn, source_system, payload_bytes, uri, required, first_keys, schema_version):
    checksum = hashlib.sha256(payload_bytes).hexdigest()
    existing = conn.execute(
        "select snapshot_id from source_snapshot where source_system=? and file_checksum=?",
        (source_system, checksum)).fetchone()
    if existing:
        return existing[0], "duplicate"
    missing = required - set(first_keys)
    status = "quarantined" if missing else "active"
    sid = conn.execute(
        "insert into source_snapshot (source_system, snapshot_date, schema_version, source_uri,"
        " file_checksum, row_count, status, ingested_at) values (?,?,?,?,?,?,?,?)",
        (source_system, date.today().isoformat(), schema_version, uri, checksum, None, status,
         datetime.now().isoformat(timespec="seconds"))).lastrowid
    if missing:
        print(f"[QUARANTINE] {source_system}: missing {missing}")
    return sid, status


def insp_row(r, snap):
    d = to_date(r.get("insp_date"))
    return dict(inspection_id=to_int(r.get("inspection_id")), usdot=to_int(r.get("dot_number")),
                insp_date=d, insp_ym=ym(d), report_state=r.get("report_state"),
                insp_level=to_int(r.get("insp_level_id")), viol_total=to_int(r.get("viol_total")),
                oos_total=to_int(r.get("oos_total")), driver_oos_total=to_int(r.get("driver_oos_total")),
                vehicle_oos_total=to_int(r.get("vehicle_oos_total")),
                change_ts=to_ts(r.get("change_date")), snap=snap)

def viol_row(r, snap):
    d = to_date(r.get("change_date"))  # violation file lacks insp_date; use change_date as proxy date
    return dict(insp_violation_id=to_int(r.get("insp_violation_id")),
                inspection_id=to_int(r.get("inspection_id")), usdot=None, viol_date=d, viol_ym=ym(d),
                viol_code=r.get("viol_code"), code_system=code_system_for(r.get("viol_code"), d),
                category_id=to_int(r.get("insp_violation_category_id")),
                is_oos=1 if r.get("out_of_service_indicator") == "Y" else 0,
                change_ts=to_ts(r.get("change_date")), snap=snap)


def main():
    insp_bytes = open(INSP_FILE, "rb").read()
    viol_bytes = open(VIOL_FILE, "rb").read()
    insp_rows = json.loads(insp_bytes)
    viol_rows = json.loads(viol_bytes)

    conn = sqlite3.connect(DB_FILE)
    conn.executescript(DDL)

    # ---- inspections ----
    sid_i, st_i = register_snapshot(conn, "inspection", insp_bytes,
        "https://data.transportation.gov/resource/fx4q-ay7w.json", INSP_REQUIRED,
        insp_rows[0].keys(), "insp_socrata_2026")
    if st_i == "duplicate":
        print(f"[idempotent] inspection file already loaded — skipping bronze/silver.")
    elif st_i == "active":
        conn.executemany("insert into bronze_inspection values (?,?,?)",
                         [(sid_i, r.get("inspection_id"), json.dumps(r)) for r in insp_rows])
        conn.executemany(INSP_UPSERT, [insp_row(r, sid_i) for r in insp_rows])
        print(f"[ok] inspections: {len(insp_rows)} rows upserted (snapshot {sid_i}).")

    # ---- violations ----
    sid_v, st_v = register_snapshot(conn, "violation", viol_bytes,
        "https://data.transportation.gov/resource/876r-jsdb.json", VIOL_REQUIRED,
        viol_rows[0].keys(), "viol_socrata_2026")
    if st_v == "duplicate":
        print(f"[idempotent] violation file already loaded — skipping bronze/silver.")
    elif st_v == "active":
        conn.executemany("insert into bronze_violation values (?,?,?)",
                         [(sid_v, r.get("insp_violation_id"), json.dumps(r)) for r in viol_rows])
        conn.executemany(VIOL_UPSERT, [viol_row(r, sid_v) for r in viol_rows])
        print(f"[ok] violations: {len(viol_rows)} rows upserted (snapshot {sid_v}).")

    conn.commit()
    prove(conn, insp_rows)
    conn.close()


def prove(conn, insp_rows):
    print("\n=== PROOF 1: parent/child integrity ===")
    ni = conn.execute("select count(*) from inspection").fetchone()[0]
    nv = conn.execute("select count(*) from violation").fetchone()[0]
    orphans = conn.execute(
        "select count(*) from violation v left join inspection i on v.inspection_id=i.inspection_id "
        "where i.inspection_id is null").fetchone()[0]
    print(f"  inspections={ni}  violations={nv}  orphan violations={orphans}")

    print("\n=== PROOF 2: date-partition key + index pruning ===")
    plan = conn.execute(
        "explain query plan select count(*) from inspection where insp_ym=?", ("2026-06",)).fetchall()
    print("  query plan:", " | ".join(p[-1] for p in plan))
    top = conn.execute("select insp_ym, count(*) c from inspection group by insp_ym "
                       "order by insp_ym desc limit 6").fetchall()
    print("  inspections by month (recent):", dict(top))

    print("\n=== PROOF 3: code_system versioning (segment-able trend) ===")
    for row in conn.execute("select code_system, count(*) c, sum(is_oos) oos from violation "
                            "group by code_system"):
        print(f"  {row[0]}: {row[1]} violations, {row[2]} out-of-service")
    print("  top violation codes:")
    for row in conn.execute("select viol_code, count(*) c from violation group by viol_code "
                            "order by c desc limit 5"):
        print(f"    {row[0]}: {row[1]}")

    print("\n=== PROOF 4: natural-key UPSERT + correction-wins guard ===")
    conn.execute("savepoint corr")   # demo only — rolled back so re-runs stay deterministic
    target = insp_rows[0]
    tid = to_int(target["inspection_id"])
    before = conn.execute("select vehicle_oos_total, change_ts from inspection where inspection_id=?",
                          (tid,)).fetchone()
    print(f"  inspection {tid}: vehicle_oos_total={before[0]} change_ts={before[1]}")

    # (a) a NEWER correction should apply
    newer = dict(target); newer["vehicle_oos_total"] = str((before[0] or 0) + 9)
    newer["change_date"] = "209901010000"  # far-future change_ts
    conn.execute(INSP_UPSERT, insp_row(newer, sid_correction(conn, "correction_new")))
    after = conn.execute("select vehicle_oos_total, change_ts from inspection where inspection_id=?",
                         (tid,)).fetchone()
    print(f"  after NEWER correction: vehicle_oos_total={after[0]} change_ts={after[1]}  "
          f"(applied={after[0]!=before[0]})")

    # (b) a STALE replay should be ignored
    stale = dict(target); stale["vehicle_oos_total"] = "0"; stale["change_date"] = "20000101 0000"
    conn.execute(INSP_UPSERT, insp_row(stale, sid_correction(conn, "correction_stale")))
    final = conn.execute("select vehicle_oos_total, change_ts from inspection where inspection_id=?",
                         (tid,)).fetchone()
    print(f"  after STALE replay:     vehicle_oos_total={final[0]} change_ts={final[1]}  "
          f"(ignored={final[0]==after[0]})")

    n_after = conn.execute("select count(*) from inspection").fetchone()[0]
    print(f"  row count unchanged by corrections: {n_after} (no duplicates)")
    conn.execute("rollback to corr")   # undo the demo mutations


def sid_correction(conn, tag):
    return conn.execute(
        "insert into source_snapshot (source_system, snapshot_date, schema_version, file_checksum,"
        " status, ingested_at) values (?,?,?,?,?,?)",
        ("inspection", date.today().isoformat(), "insp_socrata_2026", tag + os.urandom(4).hex(),
         "active", datetime.now().isoformat(timespec="seconds"))).lastrowid


if __name__ == "__main__":
    main()
