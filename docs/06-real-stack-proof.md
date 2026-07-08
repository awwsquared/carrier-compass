# Real-Stack Proof — PostgreSQL 16 + PostGIS + dbt

> **Status:** Proof record, 2026-07-07. Both SQLite PoCs are now ported to and validated on the
> **production engine**. Everything below actually ran green.

---

## 1. The stack (running locally)

- **PostgreSQL 16 + PostGIS 3.4** in Docker — `infra/docker-compose.yml`, isolated on host port **5433**
  (so it never clashes with a native PostgreSQL install on 5432). Throwaway dev credentials.
- **Schema:** `db/schema.sql` — real declarative partitioning + PostGIS + pg_trgm.
- **Loader:** `pipeline/pg_stack_poc.py` — COPY bulk loads, partition routing, correction-wins upserts.
- **Transform:** `dbt/` — dbt-postgres 1.10 project (silver → gold), with tests.

### Run it
```bash
# 1. start the database
cd infra && docker compose up -d

# 2. load real data through bronze/silver + run all raw-stack proofs
python pipeline/pg_stack_poc.py

# 3. build gold marts + run data tests
cd dbt && DBT_PROFILES_DIR="$PWD" dbt run && dbt test
```
Stop the DB with `docker compose -f infra/docker-compose.yml down` (data persists in the named
volume `cc_pgdata`; add `-v` to wipe it).

---

## 2. What was proven (all green on real data)

Loaded: **500 carriers** (census), **1,789 inspections** (6 months + the with-violations set),
**574 violations**.

| Proof | Result |
|---|---|
| **COPY bulk load** | census, inspections, violations all loaded via `COPY … FROM STDIN`, not row inserts |
| **Real declarative partitioning** | 36 monthly partitions + default on `inspection`; rows routed correctly by `insp_date` |
| **Partition PRUNING** | `EXPLAIN` of a Jan-2025 query touched **only `inspection_2025_01`** — not a full scan |
| **Correction-wins UPSERT** | on the partitioned table: newer `change_ts` applied, stale replay ignored, no dupes |
| **Violation enrichment in SQL** | all **574** violations got `usdot` + `viol_date` **from the parent inspection** via join (the real-data finding from docs/05) |
| **PostGIS functional** | `ST_Distance` Phoenix→Chicago = **1,454 mi** (correct); GiST index `inspection_geom_idx` present |
| **dbt build** | `dbt run` → `stg_inspection` (view) + `mart_carrier_monthly_metric` (table, **1,691 rows**) |
| **dbt tests** | **6/6 PASS** — `unique` + `not_null` on the mart grain, `not_null` on the `data_sufficient` guard |

The gold mart (`mart_carrier_monthly_metric`) is the read model behind the profile page's sparklines:
one row per carrier per month, `veh_oos_rate`, and a precomputed `data_sufficient` flag (≥5 inspections)
so the UI cannot accidentally show a trend built on statistical noise.

---

## 3. Architecture split now demonstrated end-to-end

```
  FMCSA Socrata ──(Python: COPY)──▶ BRONZE/SILVER (Postgres, partitioned, PostGIS)
                                          │
                                    (dbt: models + tests)
                                          ▼
                                    GOLD marts  ──▶ profile page read model
```
Python owns raw landing + silver load; **dbt owns silver→gold with tested lineage** — exactly the
"explainable, no black box" guardrail from the charter, now real rather than planned.

---

## 4. Honest caveats — what this still is NOT

- **Sample scale, not full population.** ~1.8k inspections, not the millions in the real corpus.
  COPY + partitioning are proven; partition *maintenance at scale* (automated monthly partition
  creation, retention, `pg_partman` or equivalent) is not yet built.
- **No geocoding yet.** `phy_geom` / `insp_geom` are null; PostGIS is proven *functional*, but turning
  addresses into points (for the map features) is future work.
- **`code_system` still stamped `fmcsa_current`** — the real legacy-950 → 2026-116 crosswalk isn't built.
- **SCD-2 not exercised.** `carrier` has the SCD-2 columns but we loaded a single snapshot; change
  detection across two months of census is untested.
- **dbt is minimal** — two models, built-in tests. Staging for violations/crashes, the full mart set,
  and source freshness tests remain to be added.
- **Local Docker only.** No cloud deployment, no CI, no secrets management.

---

## 5. Recommended next steps
1. **dbt breadth:** add `stg_violation`, `stg_carrier`, and `mart_carrier_profile` (the page's hot row),
   plus `accepted_values` tests on `status`/`is_oos` and source freshness checks.
2. **Second snapshot → prove SCD-2:** load two census months and verify change detection writes a new
   `carrier` version with `valid_from/valid_to`.
3. **Scale + partition automation** before a full backfill.
4. **Geocoding** to light up PostGIS/map features.
5. Then: build the profile page against `mart_carrier_profile` / `mart_carrier_monthly_metric`.
