"""
Carrier Compass — SCD Type-2 proof for the carrier dimension.

Loads TWO census snapshots into the `carrier` table (docs/03-schema.md design) and proves change
detection: a changed carrier gets a new current version while its prior version is closed
(valid_to set, is_current=false); unchanged carriers are no-ops; new carriers are inserted.
Then verifies point-in-time ("as of date") history queries.

Snapshot 1 = real FMCSA census for carriers that have inspections.
Snapshot 2 = the same, with a CONTROLLED set of changes + a few new carriers, so expected counts are
exact. (Real monthly snapshots aren't downloadable historically; the mechanism is identical.)

Run: python pipeline/scd2_carrier_poc.py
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
DSN = os.environ.get(  # local dev default; override via CC_DSN / .env
    "CC_DSN", "host=127.0.0.1 port=5433 dbname=carrier_compass user=cc password=carrier_compass_dev")

def to_int(v):
    try: return int(v)
    except (TypeError, ValueError): return None
def to_date(v):
    if not v: return None
    try: return datetime.strptime(str(v)[:8], "%Y%m%d").date()
    except ValueError: return None
def mc_docket(r):
    p, n = r.get("docket1prefix"), r.get("docket1")
    return f"{p}-{n}" if p and n else None
STATUS = {"A": "active", "I": "inactive"}

def authority_status(r):
    # operating authority from census docket status codes (A=active, I=inactive)
    codes = [r.get(f"docket{i}_status_code") for i in (1, 2, 3)]
    codes = [c for c in codes if c]
    if not codes:
        return "none"
    if "A" in codes:
        return "active"
    return STATUS.get(codes[0], codes[0])

# attributes whose change triggers a new SCD-2 version
def tracked(r):
    return dict(
        legal_name=r.get("legal_name"), dba_name=r.get("dba_name"),
        status=STATUS.get(r.get("status_code"), r.get("status_code")),
        phy_city=r.get("phy_city"), phy_state=r.get("phy_state"), phy_zip=r.get("phy_zip"),
        power_units=to_int(r.get("power_units")), total_drivers=to_int(r.get("total_drivers")),
        fleetsize=to_int(r.get("fleetsize")), mc_docket=mc_docket(r),
        authority_status=authority_status(r),
        safety_rating=r.get("safety_rating"), mcs150_date=to_date(r.get("mcs150_date")),
    )

def row_hash(t):
    canon = "|".join("" if t[k] is None else str(t[k]) for k in sorted(t))
    return hashlib.sha256(canon.encode()).digest()


def load_snapshot(cur, rows, snap_date, valid_from):
    """Apply an SCD-2 load. Returns (inserts, changed, unchanged)."""
    inserts = changed = unchanged = 0
    cur.execute("insert into source_snapshot (source_system, snapshot_date, schema_version,"
                " file_checksum, status) values ('mcmis_census',%s,'census_socrata_2026',%s,'active')"
                " returning snapshot_id", (snap_date, f"scd2-{snap_date}-{os.urandom(3).hex()}"))
    sid = cur.fetchone()[0]

    for r in rows:
        u = to_int(r.get("dot_number"))
        if not u:
            continue
        cur.execute("insert into carrier_entity (usdot, first_seen, last_seen) values (%s,%s,%s)"
                    " on conflict (usdot) do update set last_seen=excluded.last_seen",
                    (u, valid_from, valid_from))
        t = tracked(r)
        h = row_hash(t)
        cur.execute("select carrier_sk, row_hash from carrier where usdot=%s and is_current", (u,))
        cur_row = cur.fetchone()

        if cur_row is None:
            _insert_version(cur, u, t, h, valid_from, sid); inserts += 1
        elif bytes(cur_row[1]) == h:
            unchanged += 1
        else:
            cur.execute("update carrier set valid_to=%s, is_current=false where carrier_sk=%s",
                        (valid_from, cur_row[0]))
            _insert_version(cur, u, t, h, valid_from, sid); changed += 1
    return inserts, changed, unchanged


def _insert_version(cur, usdot, t, h, valid_from, sid):
    cur.execute("""insert into carrier (usdot, legal_name, dba_name, status, phy_city, phy_state,
        phy_zip, power_units, total_drivers, fleetsize, mc_docket, authority_status, safety_rating,
        mcs150_date, valid_from, valid_to, is_current, row_hash, source_snapshot_id)
        values (%(u)s,%(legal_name)s,%(dba_name)s,%(status)s,%(phy_city)s,%(phy_state)s,%(phy_zip)s,
        %(power_units)s,%(total_drivers)s,%(fleetsize)s,%(mc_docket)s,%(authority_status)s,
        %(safety_rating)s,%(mcs150_date)s, %(vf)s, null, true, %(h)s, %(sid)s)""",
        {**t, "u": usdot, "vf": valid_from, "h": h, "sid": sid})


def perturb(rows):
    """Build snapshot 2: change 30 carriers, add 5 new ones, leave the rest identical."""
    rows = [dict(r) for r in sorted(rows, key=lambda r: to_int(r.get("dot_number")) or 0)]
    changed_ids = []
    for r in rows[:30]:
        r["power_units"] = str((to_int(r.get("power_units")) or 0) + 25)     # fleet grew
        r["total_drivers"] = str((to_int(r.get("total_drivers")) or 0) + 25)
        r["phy_city"] = (r.get("phy_city") or "X") + " (moved)"              # relocated
        changed_ids.append(to_int(r.get("dot_number")))
    max_u = max(to_int(r.get("dot_number")) or 0 for r in rows)
    new_ids = list(range(max_u + 1, max_u + 6))
    for i, nu in enumerate(new_ids):
        rows.append({"dot_number": str(nu), "legal_name": f"NEW CARRIER {i+1} LLC",
                     "status_code": "A", "phy_state": "TX", "power_units": "10",
                     "total_drivers": "9", "mcs150_date": "20260601"})
    return rows, changed_ids, new_ids


def main():
    census = json.load(open(os.path.join(SCRATCH, "census_events.json"), encoding="utf-8"))
    s1_from = date(2026, 5, 1)
    s2_from = date(2026, 6, 1)

    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        # idempotent migration: create-if-not-exists won't add a new column to an existing table
        cur.execute("alter table carrier add column if not exists authority_status text")
        cur.execute("truncate carrier, carrier_entity restart identity cascade")
        conn.commit()

        i1, c1, u1 = load_snapshot(cur, census, s1_from, s1_from)
        conn.commit()
        print(f"[snapshot 1 @ {s1_from}] inserts={i1} changed={c1} unchanged={u1}")

        s2, changed_ids, new_ids = perturb(census)
        i2, c2, u2 = load_snapshot(cur, s2, s2_from, s2_from)
        conn.commit()
        print(f"[snapshot 2 @ {s2_from}] inserts={i2} changed={c2} unchanged={u2}  "
              f"(expected inserts=5, changed=30)")

        prove(cur, changed_ids[0], new_ids[0], s1_from, s2_from)


def prove(cur, changed_usdot, new_usdot, s1_from, s2_from):
    print("\n=== SCD-2 PROOF ===")
    cur.execute("select count(*) from carrier"); total = cur.fetchone()[0]
    cur.execute("select count(*) from carrier where is_current"); curr = cur.fetchone()[0]
    cur.execute("select count(*) from carrier where not is_current"); hist = cur.fetchone()[0]
    cur.execute("select count(*) from (select usdot from carrier group by usdot having count(*)>1) x")
    multi = cur.fetchone()[0]
    print(f"  total versions={total}  current={curr}  historical={hist}  carriers w/ >1 version={multi}")

    print(f"\n  history for a CHANGED carrier (usdot {changed_usdot}):")
    cur.execute("""select power_units, phy_city, valid_from, valid_to, is_current
                   from carrier where usdot=%s order by valid_from""", (changed_usdot,))
    for pu, city, vf, vt, cur_flag in cur.fetchall():
        window = f"{vf}..{vt if vt else 'now'}"
        print(f"    power_units={pu:<6} city={city!r:<24} valid {window:<24} current={cur_flag}")

    print(f"\n  point-in-time query (as-of dates) for usdot {changed_usdot}:")
    for asof in (date(2026, 5, 15), date(2026, 6, 15)):
        cur.execute("""select power_units from carrier
                       where usdot=%s and valid_from<=%s and (valid_to is null or valid_to>%s)""",
                    (changed_usdot, asof, asof))
        print(f"    as of {asof}: power_units={cur.fetchone()[0]}")

    cur.execute("select legal_name, valid_from from carrier where usdot=%s", (new_usdot,))
    r = cur.fetchone()
    print(f"\n  NEW carrier added in snapshot 2: usdot {new_usdot} {r[0]!r} valid_from={r[1]}")


if __name__ == "__main__":
    main()
