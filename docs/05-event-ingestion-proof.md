# Event Ingestion — Proof & Findings

> **Status:** Proof record, 2026-07-07. Documents what `pipeline/ingest_events_poc.py` demonstrated
> on **real** FMCSA inspection + violation data, and the schema corrections it forced.
> This is the "PROVE IT" for event-shaped data (the census PoC only proved snapshot-shaped data).

---

## 1. What was proven (real data, real run)

Sources (FMCSA, via Socrata on `data.transportation.gov`):
- **`fx4q-ay7w` — Vehicle Inspection File** (63 cols) → `inspection` (header). 289 rows sampled.
- **`876r-jsdb` — Vehicle Inspections and Violations** (14 cols) → `violation` (detail). 574 rows.

| # | Property | Result |
|---|---|---|
| 1 | **Parent/child integrity** | 289 inspections, 574 violations, **0 orphans** — every violation FK-joins to a real inspection |
| 2 | **Date-partition key + pruning** | query planner used `COVERING INDEX inspection_ym_idx` — proves the pruning concept |
| 3 | **code_system versioning** | all 574 violations tagged with taxonomy era; trends can `GROUP BY code_system` (no silent 2026-boundary mixing) |
| 4 | **Natural-key UPSERT + correction-wins** | newer `change_date` correction **applied**; stale replay **ignored**; **no duplicate rows** |
| — | **File-level idempotency** | re-run skipped both files by SHA-256 checksum |

Proof 4 verbatim from the run:
```
inspection 88324861: vehicle_oos_total=1  change_ts=202607052133
after NEWER correction: vehicle_oos_total=10  (applied=True)
after STALE replay:     vehicle_oos_total=10  (ignored=True)
row count unchanged by corrections: 289 (no duplicates)
```
This correction-wins guard (`... do update ... where excluded.change_ts > stored.change_ts`) is the
defining behavior of event ingestion: crash/inspection records get *state-corrected* weeks later, and
replayed snapshots must never overwrite newer truth or create duplicates.

---

## 2. Schema corrections this forced (feeds `03-schema.md`)

- **Natural keys confirmed:** `inspection.inspection_id` and `violation.insp_violation_id` are stable
  unique integers — good primary keys. No orphans in the sample.
- **Violations have NO `dot_number` and NO `insp_date`** — only `inspection_id`. So `violation.usdot`
  and the true violation date **must be derived by joining to the parent inspection** in the silver
  transform. (Our schema already denormalizes `usdot` onto `violation` for query speed — this is where
  that value comes from. The PoC left `usdot` null and proxied the date from `change_date`; production
  must enrich from the parent.)
- **`change_date` is the correction mechanism** (`'YYYYMMDD HHMM'`). Parse to a comparable
  `YYYYMMDDHHMM` string for the guard. This is the field that makes upserts safe.
- **Violation categories:** `insp_violation_category_id` + `viol_code` (e.g. `395.8D11-HOSF`,
  `392.2-SLLSR`). Mapping `category_id`/code-prefix → BASIC category is a reference-table task.
- **Inspection file is rich** (63 cols): `insp_level_id`, `oos_total`, `driver_oos_total`,
  `vehicle_oos_total`, `report_state`, carrier name/address at inspection time, hazmat fields — enough
  to power the safety dashboard's OOS metrics directly.
- **All text, dates `YYYYMMDD`, nulls omitted** — same Socrata rules as census; numeric `$where`
  filters 400 (filter in Python or cast in SoQL).

---

## 3. Honest caveats — what this did NOT prove

- **Real partitioning:** SQLite has no declarative partitioning; we proved the *index-pruning concept*
  via a `YYYY-MM` key. Postgres will use `PARTITION BY RANGE (insp_date)`. Not yet validated in Postgres.
- **Single-month sample:** the sample (most-recent inspections with violations) all fell in one month,
  so the "by month" rollup showed one bucket. The index/pruning proof stands; multi-month distribution
  is untested. A dated backfill would exercise it.
- **`code_system` tagging is mechanism-only:** every row was stamped `fmcsa_current`. The real
  legacy-950 → 2026-116 crosswalk is not yet built; we proved the *column and query pattern*, not the
  mapping.
- **Scale:** 289+574 rows, not millions. Postgres `COPY`, partition maintenance, and pagination of the
  full event history remain unproven.
- **Geospatial:** inspection `location` is a description, not lat/long — PostGIS `insp_geom` needs
  geocoding later.

---

## 4. Status vs. the pipeline plan

Checks off `04-ingestion-pipeline.md` open item "prove a second source (inspections)". The event path
— bronze landing, provenance, idempotency, natural-key upsert with correction-wins, date-key indexing,
and code-system tagging — now works end-to-end on real data.

**Next unproven frontier (recommended):** stand up **PostgreSQL + PostGIS + dbt** and port both PoCs
to it — real declarative partitioning, `COPY`-based bulk loads, SCD-2 for the carrier dimension, and
dbt models/tests for silver + gold. That moves us from "proven in SQLite" to "runs on the real stack."
