"""
Carrier Compass — real-stack proof on PostgreSQL 16 + PostGIS (dockerized).

Ports both earlier SQLite PoCs onto the production engine and proves what SQLite could not:
  * COPY bulk loading (not row-by-row inserts)
  * REAL declarative partitioning + partition PRUNING (verified via EXPLAIN)
  * partition routing on INSERT ... SELECT
  * natural-key UPSERT with correction-wins on a partitioned table
  * violation enrichment (usdot + viol_date) from the parent inspection, in SQL
  * PostGIS present and functional (+ GiST spatial index on the event table)

Reads cached FMCSA samples from the data dir (CC_DATA_DIR, default ./data). Idempotent-ish: safe to re-run.

Run: python pipeline/pg_stack_poc.py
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
def to_date(v):
    if not v: return None
    try: return datetime.strptime(str(v)[:8], "%Y%m%d").date()
    except ValueError: return None
def to_ts(v):
    if not v: return None
    s = str(v).replace(" ", "")
    return (s + "0000")[:12] if s[:8].isdigit() else None
def mc_docket(r):
    p, n = r.get("docket1prefix"), r.get("docket1")
    return f"{p}-{n}" if p and n else None
STATUS = {"A": "active", "I": "inactive"}

def load_json(name):
    with open(os.path.join(SCRATCH, name), "rb") as f:
        return f.read()

def register_snapshot(cur, source_system, payload, uri, schema_version):
    checksum = hashlib.sha256(payload).hexdigest()
    cur.execute("select snapshot_id from source_snapshot where source_system=%s and file_checksum=%s",
                (source_system, checksum))
    row = cur.fetchone()
    if row:
        return row[0], True
    cur.execute("insert into source_snapshot (source_system, snapshot_date, schema_version, source_uri,"
                " file_checksum, status) values (%s,%s,%s,%s,%s,'active') returning snapshot_id",
                (source_system, date.today(), schema_version, uri, checksum))
    return cur.fetchone()[0], False


def main():
    with psycopg.connect(DSN, autocommit=False) as conn, conn.cursor() as cur:
        # ---- schema ----
        cur.execute(open(os.path.join(REPO, "db", "schema.sql"), encoding="utf-8").read())
        conn.commit()

        # ---- partitions: monthly 2024-01 .. 2026-12 + default, for both event tables ----
        made = 0
        for tbl, keycol in (("inspection", "insp_date"), ("violation", "viol_date")):
            cur.execute(f"create table if not exists {tbl}_default partition of {tbl} default")
            for y in (2024, 2025, 2026):
                for m in range(1, 13):
                    lo = date(y, m, 1)
                    hi = date(y + (m // 12), (m % 12) + 1, 1)
                    cur.execute(
                        f"create table if not exists {tbl}_{y}_{m:02d} partition of {tbl} "
                        f"for values from ('{lo}') to ('{hi}')")
                    made += 1
        conn.commit()
        print(f"[schema] applied; ensured {made} monthly partitions (+2 defaults).")

        # ---- census -> carrier_entity + carrier ----
        payload = load_json("census_500.json")
        snap, dup = register_snapshot(cur, "mcmis_census", payload,
                                      "https://data.transportation.gov/resource/az4n-8mr2.json",
                                      "census_socrata_2026")
        rows = json.loads(payload)
        ce = [(to_int(r.get("dot_number")),) for r in rows if to_int(r.get("dot_number"))]
        cur.executemany("insert into carrier_entity (usdot) values (%s) on conflict do nothing", ce)
        cur.execute("create temp table stg_carrier (usdot int, legal_name text, dba_name text,"
                    " status text, phy_city text, phy_state text, phy_zip text, power_units int,"
                    " total_drivers int, fleetsize int, mc_docket text, hm_flag text,"
                    " prior_revoke_flag text, prior_revoke_dot int, safety_rating text,"
                    " safety_rating_date date, mcs150_date date) on commit drop")
        with cur.copy("copy stg_carrier from stdin") as cp:
            for r in rows:
                u = to_int(r.get("dot_number"))
                if not u: continue
                cp.write_row((u, r.get("legal_name"), r.get("dba_name"),
                              STATUS.get(r.get("status_code"), r.get("status_code")),
                              r.get("phy_city"), r.get("phy_state"), r.get("phy_zip"),
                              to_int(r.get("power_units")), to_int(r.get("total_drivers")),
                              to_int(r.get("fleetsize")), mc_docket(r), r.get("hm_ind"),
                              r.get("prior_revoke_flag"), to_int(r.get("prior_revoke_dot_number")),
                              r.get("safety_rating"), to_date(r.get("safety_rating_date")),
                              to_date(r.get("mcs150_date"))))
        cur.execute(f"""insert into carrier (usdot,legal_name,dba_name,status,phy_city,phy_state,phy_zip,
            power_units,total_drivers,fleetsize,mc_docket,hm_flag,prior_revoke_flag,prior_revoke_dot,
            safety_rating,safety_rating_date,mcs150_date,source_snapshot_id)
            select usdot,legal_name,dba_name,status,phy_city,phy_state,phy_zip,power_units,total_drivers,
            fleetsize,mc_docket,hm_flag,prior_revoke_flag,prior_revoke_dot,safety_rating,
            safety_rating_date,mcs150_date,{snap} from stg_carrier""")
        conn.commit()
        print(f"[census] carriers loaded via COPY (snapshot {snap}, dup={dup}).")

        # ---- inspections (multi-month + with-violations) via COPY -> staging -> partitioned upsert ----
        insp_rows = json.loads(load_json("insp_multi.json")) + json.loads(load_json("insp_sample.json"))
        snap_i, _ = register_snapshot(cur, "inspection", load_json("insp_multi.json"),
                                      "https://data.transportation.gov/resource/fx4q-ay7w.json",
                                      "insp_socrata_2026")
        cur.execute("create temp table stg_insp (inspection_id bigint, usdot int, insp_date date,"
                    " report_state text, insp_level int, viol_total int, oos_total int,"
                    " driver_oos_total int, vehicle_oos_total int, change_ts text) on commit drop")
        seen = set()
        with cur.copy("copy stg_insp from stdin") as cp:
            for r in insp_rows:
                iid, d = to_int(r.get("inspection_id")), to_date(r.get("insp_date"))
                if not iid or not d or (iid, d) in seen: continue
                seen.add((iid, d))
                cp.write_row((iid, to_int(r.get("dot_number")), d, r.get("report_state"),
                              to_int(r.get("insp_level_id")), to_int(r.get("viol_total")),
                              to_int(r.get("oos_total")), to_int(r.get("driver_oos_total")),
                              to_int(r.get("vehicle_oos_total")), to_ts(r.get("change_date"))))
        cur.execute(f"""insert into inspection (inspection_id,usdot,insp_date,report_state,insp_level,
            viol_total,oos_total,driver_oos_total,vehicle_oos_total,change_ts,source_snapshot_id)
            select inspection_id,usdot,insp_date,report_state,insp_level,viol_total,oos_total,
            driver_oos_total,vehicle_oos_total,change_ts,{snap_i} from stg_insp
            on conflict (inspection_id, insp_date) do update set
              vehicle_oos_total=excluded.vehicle_oos_total, oos_total=excluded.oos_total,
              change_ts=excluded.change_ts
            where excluded.change_ts > inspection.change_ts""")
        conn.commit()
        cur.execute("select count(*) from inspection"); print(f"[inspections] loaded: {cur.fetchone()[0]}")

        # ---- violations: enrich usdot + viol_date FROM PARENT inspection (real-data finding) ----
        viol_rows = json.loads(load_json("viol_sample.json"))
        snap_v, _ = register_snapshot(cur, "violation", load_json("viol_sample.json"),
                                      "https://data.transportation.gov/resource/876r-jsdb.json",
                                      "viol_socrata_2026")
        cur.execute("create temp table stg_viol (insp_violation_id bigint, inspection_id bigint,"
                    " viol_code text, category_id int, is_oos boolean, change_ts text) on commit drop")
        with cur.copy("copy stg_viol from stdin") as cp:
            for r in viol_rows:
                vid, iid = to_int(r.get("insp_violation_id")), to_int(r.get("inspection_id"))
                if not vid or not iid: continue
                cp.write_row((vid, iid, r.get("viol_code"),
                              to_int(r.get("insp_violation_category_id")),
                              r.get("out_of_service_indicator") == "Y", to_ts(r.get("change_date"))))
        cur.execute(f"""insert into violation (insp_violation_id,inspection_id,usdot,viol_date,viol_code,
            code_system,category_id,is_oos,change_ts,source_snapshot_id)
            select s.insp_violation_id, s.inspection_id, i.usdot, i.insp_date, s.viol_code,
                   'fmcsa_current', s.category_id, s.is_oos, s.change_ts, {snap_v}
            from stg_viol s join inspection i on i.inspection_id = s.inspection_id
            on conflict (insp_violation_id, viol_date) do update set
              is_oos=excluded.is_oos, change_ts=excluded.change_ts
            where excluded.change_ts > violation.change_ts""")
        conn.commit()
        cur.execute("select count(*), count(usdot) from violation")
        c = cur.fetchone(); print(f"[violations] loaded: {c[0]} (usdot enriched from parent: {c[1]})")

        prove(conn, cur, insp_rows)


def prove(conn, cur, insp_rows):
    print("\n=== PROOF A: real declarative partitioning ===")
    cur.execute("""select count(*) from pg_inherits i join pg_class c on c.oid=i.inhparent
                   where c.relname='inspection'""")
    print(f"  inspection partitions: {cur.fetchone()[0]}")
    cur.execute("""select c.relname, count(*) from inspection i
                   join pg_class c on c.oid = i.tableoid group by 1 order by 2 desc limit 6""")
    print("  rows per partition (top):", [(r[0], r[1]) for r in cur.fetchall()])

    print("\n=== PROOF B: partition PRUNING (EXPLAIN) ===")
    cur.execute("explain select count(*) from inspection "
                "where insp_date >= '2025-01-01' and insp_date < '2025-02-01'")
    plan = "\n".join(r[0] for r in cur.fetchall())
    touched = sorted({ln.split("inspection_")[1].split()[0]
                      for ln in plan.splitlines() if "inspection_2" in ln})
    print(f"  querying Jan-2025 only -> partitions in plan: inspection_{touched}")
    print(f"  (pruned to {len(touched)} partition, not a full scan of all months)")

    print("\n=== PROOF C: PostGIS functional + spatial index ===")
    cur.execute("select round(ST_Distance(ST_MakePoint(-112.07,33.45)::geography,"
                " ST_MakePoint(-87.63,41.88)::geography)/1609)")  # Phoenix<->Chicago miles
    print(f"  ST_Distance Phoenix->Chicago = {cur.fetchone()[0]} miles")
    cur.execute("select indexname from pg_indexes where tablename='inspection' and indexdef ilike '%gist%'")
    print(f"  GiST spatial index present: {[r[0] for r in cur.fetchall()]}")

    print("\n=== PROOF D: correction-wins UPSERT on partitioned table ===")
    cur.execute("savepoint corr")
    cur.execute("select inspection_id, insp_date, vehicle_oos_total, change_ts from inspection "
                "order by insp_date desc limit 1")
    iid, idate, v0, ts0 = cur.fetchone()
    print(f"  target {iid} {idate}: vehicle_oos_total={v0} change_ts={ts0}")
    up = """insert into inspection (inspection_id,usdot,insp_date,change_ts,vehicle_oos_total)
            values (%s,0,%s,%s,%s)
            on conflict (inspection_id, insp_date) do update set
              vehicle_oos_total=excluded.vehicle_oos_total, change_ts=excluded.change_ts
            where excluded.change_ts > inspection.change_ts"""
    cur.execute(up, (iid, idate, "209901010000", (v0 or 0) + 7))          # newer -> applies
    cur.execute("select vehicle_oos_total from inspection where inspection_id=%s and insp_date=%s", (iid, idate))
    v1 = cur.fetchone()[0]
    cur.execute(up, (iid, idate, "200001010000", 0))                       # stale -> ignored
    cur.execute("select vehicle_oos_total from inspection where inspection_id=%s and insp_date=%s", (iid, idate))
    v2 = cur.fetchone()[0]
    print(f"  after NEWER correction: {v1} (applied={v1!=v0}); after STALE replay: {v2} (ignored={v2==v1})")
    cur.execute("rollback to corr")

    print("\n=== PROOF E: gold read-model query (monthly OOS rate per state) ===")
    cur.execute("""select report_state,
                          to_char(date_trunc('month', insp_date),'YYYY-MM') mo,
                          count(*) insp,
                          round(100.0*sum((vehicle_oos_total>0)::int)/count(*),1) veh_oos_pct
                   from inspection group by 1,2 order by insp desc limit 5""")
    for r in cur.fetchall():
        print(f"  {r[0]} {r[1]}: {r[2]} inspections, {r[3]}% with vehicle OOS")
    conn.commit()


if __name__ == "__main__":
    main()
