"""
Carrier Compass — crash ingestion (SMS Input - Crash, dataset 4wxs-vbns).

Adds the third event source. New wrinkles vs inspections/violations:
  * report_date is 'DD-MON-YY' (e.g. 26-SEP-25) — a different format from the YYYYMMDD sources.
  * tow_away is 'true'/'false'; not_preventable is 'true'/null.
  * NO change_date -> upsert on natural key without a correction-wins guard (ON CONFLICT DO NOTHING).
  * DYNAMIC monthly partition creation from the data's actual date range (what pg_partman automates).

Derived fields: severity (fatal|injury|tow) and preventability (not_preventable|not_reviewed).
A crash here does NOT imply carrier fault.

Run: python pipeline/load_crashes_poc.py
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

def crash_date(v):
    if not v: return None
    try: return datetime.strptime(str(v).strip(), "%d-%b-%y").date()   # 26-SEP-25
    except ValueError: return None

def to_bool(v):
    return True if str(v).lower() == "true" else (False if str(v).lower() == "false" else None)

def severity(fat, inj, tow):
    if (fat or 0) > 0: return "fatal"
    if (inj or 0) > 0: return "injury"
    if tow: return "tow"
    return "other"

def preventability(v):
    return "not_preventable" if str(v).lower() == "true" else "not_reviewed"


def main():
    rows = json.load(open(os.path.join(SCRATCH, "crash_events.json"), encoding="utf-8"))
    payload = open(os.path.join(SCRATCH, "crash_events.json"), "rb").read()

    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute(open(os.path.join(REPO, "db", "schema.sql"), encoding="utf-8").read())
        conn.commit()

        # parse + typed-project up front so we can compute the partition range
        parsed, months = [], set()
        for r in rows:
            d = crash_date(r.get("report_date"))
            rn, sq = r.get("report_number"), to_int(r.get("report_seq_no"))
            if not d or not rn or sq is None:
                continue
            fat, inj = to_int(r.get("fatalities")), to_int(r.get("injuries"))
            tow = to_bool(r.get("tow_away"))
            parsed.append((rn, sq, to_int(r.get("dot_number")), d, r.get("report_state"),
                           fat, inj, tow, severity(fat, inj, tow),
                           preventability(r.get("not_preventable")), to_bool(r.get("hazmat_released"))))
            months.add((d.year, d.month))

        # DYNAMIC partition creation (pg_partman-style) for exactly the months present
        cur.execute("create table if not exists crash_default partition of crash default")
        for y, m in sorted(months):
            lo = date(y, m, 1)
            hi = date(y + (m // 12), (m % 12) + 1, 1)
            cur.execute(f"create table if not exists crash_{y}_{m:02d} partition of crash "
                        f"for values from ('{lo}') to ('{hi}')")
        conn.commit()
        print(f"[partitions] created {len(months)} monthly crash partitions "
              f"(range {min(months)} .. {max(months)})")

        # provenance
        checksum = hashlib.sha256(payload).hexdigest()
        cur.execute("insert into source_snapshot (source_system, snapshot_date, schema_version,"
                    " source_uri, file_checksum, status) values ('crash',%s,'crash_socrata_2026',%s,%s,'active')"
                    " on conflict (source_system, file_checksum) do update set status='active'"
                    " returning snapshot_id", (date.today(),
                    "https://data.transportation.gov/resource/4wxs-vbns.json", checksum))
        snap = cur.fetchone()[0]

        # COPY -> staging -> upsert (no change_date -> DO NOTHING keeps it idempotent)
        cur.execute("create temp table stg_crash (report_number text, report_seq_no smallint, usdot int,"
                    " crash_date date, report_state text, fatalities smallint, injuries smallint,"
                    " tow_away boolean, severity text, preventability text, hazmat_released boolean)"
                    " on commit drop")
        with cur.copy("copy stg_crash from stdin") as cp:
            for t in parsed:
                cp.write_row(t)
        cur.execute(f"""insert into crash (report_number, report_seq_no, usdot, crash_date, report_state,
            fatalities, injuries, tow_away, severity, preventability, hazmat_released, source_snapshot_id)
            select report_number, report_seq_no, usdot, crash_date, report_state, fatalities, injuries,
                   tow_away, severity, preventability, hazmat_released, {snap} from stg_crash
            on conflict (report_number, report_seq_no, crash_date) do nothing""")
        conn.commit()

        prove(cur)


def prove(cur):
    print("\n=== CRASH PROOF ===")
    cur.execute("select count(*) from crash"); print(f"  crashes loaded: {cur.fetchone()[0]}")
    cur.execute("""select count(*) from pg_inherits i join pg_class c on c.oid=i.inhparent
                   where c.relname='crash'"""); print(f"  crash partitions: {cur.fetchone()[0]}")

    print("  by severity:")
    cur.execute("select severity, count(*) from crash group by 1 order by 2 desc")
    for s, n in cur.fetchall(): print(f"    {s}: {n}")

    cur.execute("select preventability, count(*) from crash group by 1 order by 2 desc")
    print("  preventability:", dict(cur.fetchall()))

    print("\n  partition pruning (2025 only):")
    cur.execute("explain select count(*) from crash where crash_date >= '2025-01-01' and crash_date < '2025-02-01'")
    plan = "\n".join(r[0] for r in cur.fetchall())
    touched = sorted({ln.split("crash_")[1].split()[0] for ln in plan.splitlines() if "crash_2" in ln})
    print(f"    partitions in plan: crash_{touched}")

    print("\n  top carriers by crash count (with names):")
    cur.execute("""select cr.usdot, coalesce(left(c.legal_name,26),'?') nm, count(*) crashes,
                          sum((cr.severity='fatal')::int) fatal
                   from crash cr left join carrier c on c.usdot=cr.usdot and c.is_current
                   group by 1,2 order by crashes desc limit 6""")
    for u, nm, n, f in cur.fetchall():
        print(f"    {u:>8} {nm:<26} crashes={n:<4} fatal={f}")
    cur.execute("select 1")  # keep tx tidy


if __name__ == "__main__":
    main()
