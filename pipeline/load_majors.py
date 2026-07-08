"""
Carrier Compass — load major named carriers (Amazon, Walmart, UPS, FedEx, Crete, CR England, ...).

Additive loader: inserts the majors' census rows into the carrier dimension (as current versions,
skipping any usdot we already have) and their crashes into the partitioned crash table. Run AFTER
the sample loaders; rebuild dbt afterwards.

Run: python pipeline/load_majors.py
"""

import hashlib
import json
import os
from datetime import date, datetime

import psycopg

SCRATCH = os.environ.get(
    "CC_DATA_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"),
)
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DSN = os.environ.get(  # local dev default; override via CC_DSN / .env
    "CC_DSN", "host=127.0.0.1 port=5433 dbname=carrier_compass user=cc password=carrier_compass_dev")

def to_int(v):
    try: return int(v)
    except (TypeError, ValueError): return None
def to_date_ymd(v):
    if not v: return None
    try: return datetime.strptime(str(v)[:8], "%Y%m%d").date()
    except ValueError: return None
def crash_date(v):
    if not v: return None
    try: return datetime.strptime(str(v).strip(), "%d-%b-%y").date()
    except ValueError: return None
def to_bool(v):
    s = str(v).lower(); return True if s == "true" else (False if s == "false" else None)
def mc_docket(r):
    p, n = r.get("docket1prefix"), r.get("docket1")
    return f"{p}-{n}" if p and n else None
STATUS = {"A": "active", "I": "inactive"}
def authority_status(r):
    codes = [r.get(f"docket{i}_status_code") for i in (1, 2, 3)]
    codes = [c for c in codes if c]
    if not codes: return "none"
    if "A" in codes: return "active"
    return STATUS.get(codes[0], codes[0])
def severity(f, i, tow):
    if (f or 0) > 0: return "fatal"
    if (i or 0) > 0: return "injury"
    return "tow" if tow else "other"


def main():
    census = json.load(open(os.path.join(SCRATCH, "census_majors.json"), encoding="utf-8"))
    crashes = json.load(open(os.path.join(SCRATCH, "crash_majors.json"), encoding="utf-8"))

    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute(open(os.path.join(REPO, "db", "schema.sql"), encoding="utf-8").read())
        cur.execute("alter table carrier add column if not exists authority_status text")
        conn.commit()

        # ---- carriers (skip usdots we already have current) ----
        added = skipped = 0
        cur.execute("insert into source_snapshot (source_system, snapshot_date, schema_version,"
                    " file_checksum, status) values ('mcmis_census',%s,'census_majors',%s,'active')"
                    " returning snapshot_id",
                    (date.today(), "majors-" + hashlib.sha256(str(len(census)).encode()).hexdigest()[:10]))
        snap = cur.fetchone()[0]
        for r in census:
            u = to_int(r.get("dot_number"))
            if not u:
                continue
            cur.execute("insert into carrier_entity (usdot, first_seen, last_seen) values (%s,%s,%s)"
                        " on conflict (usdot) do nothing", (u, date.today(), date.today()))
            cur.execute("select 1 from carrier where usdot=%s and is_current", (u,))
            if cur.fetchone():
                skipped += 1
                continue
            cur.execute("""insert into carrier (usdot, legal_name, dba_name, status, phy_city, phy_state,
                phy_zip, power_units, total_drivers, fleetsize, mc_docket, authority_status,
                safety_rating, safety_rating_date, mcs150_date, valid_from, is_current, source_snapshot_id)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s)""",
                (u, r.get("legal_name"), r.get("dba_name"),
                 STATUS.get(r.get("status_code"), r.get("status_code")),
                 r.get("phy_city"), r.get("phy_state"), r.get("phy_zip"),
                 to_int(r.get("power_units")), to_int(r.get("total_drivers")), to_int(r.get("fleetsize")),
                 mc_docket(r), authority_status(r), r.get("safety_rating"),
                 to_date_ymd(r.get("safety_rating_date")), to_date_ymd(r.get("mcs150_date")),
                 date.today(), snap))
            added += 1
        conn.commit()
        print(f"[carriers] added {added}, skipped {skipped} already-present")

        # ---- crashes (dynamic partitions + upsert) ----
        parsed, months = [], set()
        for r in crashes:
            d = crash_date(r.get("report_date"))
            rn, sq = r.get("report_number"), to_int(r.get("report_seq_no"))
            if not d or not rn or sq is None:
                continue
            f, i = to_int(r.get("fatalities")), to_int(r.get("injuries"))
            tow = to_bool(r.get("tow_away"))
            parsed.append((rn, sq, to_int(r.get("dot_number")), d, r.get("report_state"), f, i, tow,
                           severity(f, i, tow),
                           "not_preventable" if str(r.get("not_preventable")).lower() == "true" else "not_reviewed",
                           to_bool(r.get("hazmat_released"))))
            months.add((d.year, d.month))
        cur.execute("create table if not exists crash_default partition of crash default")
        for y, m in sorted(months):
            lo = date(y, m, 1); hi = date(y + (m // 12), (m % 12) + 1, 1)
            cur.execute(f"create table if not exists crash_{y}_{m:02d} partition of crash "
                        f"for values from ('{lo}') to ('{hi}')")
        cur.execute("insert into source_snapshot (source_system, snapshot_date, schema_version,"
                    " file_checksum, status) values ('crash',%s,'crash_majors',%s,'active') returning snapshot_id",
                    (date.today(), "cmaj-" + hashlib.sha256(str(len(parsed)).encode()).hexdigest()[:10]))
        csnap = cur.fetchone()[0]
        cur.execute("create temp table stg_cm (report_number text, report_seq_no smallint, usdot int,"
                    " crash_date date, report_state text, fatalities smallint, injuries smallint,"
                    " tow_away boolean, severity text, preventability text, hazmat_released boolean) on commit drop")
        with cur.copy("copy stg_cm from stdin") as cp:
            for t in parsed:
                cp.write_row(t)
        cur.execute(f"""insert into crash (report_number, report_seq_no, usdot, crash_date, report_state,
            fatalities, injuries, tow_away, severity, preventability, hazmat_released, source_snapshot_id)
            select report_number, report_seq_no, usdot, crash_date, report_state, fatalities, injuries,
                   tow_away, severity, preventability, hazmat_released, {csnap} from stg_cm
            on conflict (report_number, report_seq_no, crash_date) do nothing""")
        conn.commit()
        cur.execute("select count(*) from crash"); print(f"[crashes] total now: {cur.fetchone()[0]}")


if __name__ == "__main__":
    main()
