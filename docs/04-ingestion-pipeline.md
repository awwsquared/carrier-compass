# Ingestion Pipeline — Carrier Compass

> **Status:** Living document. First draft, 2026-07-07 — **grounded in a real run**, not just design.
> The concepts below are demonstrated end-to-end in `pipeline/ingest_census_poc.py`, which loaded
> 500 real FMCSA census rows through bronze → silver and proved idempotency, provenance, and
> quarantine-on-bad-schema. This doc explains the pattern and how it scales to the full population.

---

## 1. The flow (proven)

```
  Socrata / bulk file / QCMobile
        │  fetch (paginated), record checksum + row_count
        ▼
  [1] PROVENANCE   insert source_snapshot (status='ingesting')
        │
  [2] IDEMPOTENCY  seen this checksum before? → skip entirely
        │
  [3] VALIDATE     required columns present? → else status='quarantined', STOP
        │
  [4] BRONZE       land raw rows untouched (+ snapshot_id), append-only
        │
  [5] SILVER       typed / renamed / parsed transform (dbt in prod)
        │
  [6] GOLD         aggregate → carrier_profile, carrier_monthly_metric (dbt in prod)
        ▼
  mark source_snapshot status='active'
```

Steps 1–5 are implemented and run today in the PoC. Steps 5–6 move to dbt for production (PoC does a
minimal inline silver transform to prove the shape).

---

## 2. Why each step exists (lessons from the real run)

### Provenance first (`source_snapshot`)
Every row we ever store points back to the exact file it came from, with a `snapshot_date` and
`schema_version`. This is what makes the profile page's honest "as of" dating *true*. It's also our
MOTUS insurance: when FMCSA changes a schema, we bump `schema_version` and the old and new files
coexist without collision.

### Idempotency by checksum
The PoC's second run skipped cleanly because the SHA-256 of the payload already existed in
`source_snapshot`. This means the monthly job is **safe to re-run** — no dedupe logic, no double-counts.
Real files are large; re-running after a mid-job failure must be free of side effects, and this delivers it.

### Validate → quarantine (never poison the warehouse)
Before any transform, we assert the required columns are present. If not, the snapshot is recorded with
`status='quarantined'` and **nothing** flows to bronze/silver. Given MOTUS is actively reshaping these
files in 2026, silent ingestion of a changed schema is the failure mode we most need to prevent. Fail
loud, quarantine, alert, fix the mapping, re-run.

### Bronze is immutable
Raw rows land untouched (as JSON here; as typed staging tables in Postgres in prod), tagged with
`snapshot_id`. If a transform is wrong — or a column meaning shifts — we correct the logic and rebuild
silver/gold from bronze. No re-fetch, no data loss.

### Socrata gotchas the run taught us (encode these permanently)
- **Null keys are omitted** from JSON rows → discover schema from `/api/views/{id}.json` (147 columns),
  never from sampling. Transforms use defensive `.get()`.
- **Everything is a string**; dates are `YYYYMMDD` → parse in the silver step (`to_int`, `to_date`).
- **Coded values** (`status_code='I'`, `safety_rating='S'`) need lookup tables.

---

## 3. Scaling from PoC to full population

The PoC loaded 500 rows from a local sample. Production changes, in priority order:

| Concern | PoC | Production |
|---|---|---|
| Volume | 500 rows, one JSON | ~600k active carriers; millions of inspection/crash events |
| Fetch | cached file | **Paginate** Socrata via `$limit`/`$offset` (or `$order` + cursor); free **app token** to lift rate limits; or use the bulk MCMIS snapshot for full history |
| Load | `executemany` inserts | Postgres `COPY` from staging files (orders of magnitude faster) |
| Store | SQLite | PostgreSQL 15+ / PostGIS; event tables range-partitioned by date |
| Transform | inline Python | **dbt** models (versioned, tested, documented) for silver + gold |
| Incremental | full reload | Census = monthly full snapshot (SCD-2 change detection); events = append new + late-arriving corrections keyed by natural id |
| Orchestration | manual run | **cron → Dagster** as it grows; monthly cadence matches SMS refresh |

**Event tables (inspections/crashes/violations)** are the real volume. Load pattern: land to bronze,
then `insert … on conflict (natural_id) do update` into partitioned silver so late-arriving state
corrections (common in crash data) are handled without duplicates.

---

## 4. dbt's role (production silver/gold)

- **Bronze** stays outside dbt: plain Python + `COPY` loaders own the raw landing (dbt shouldn't fetch).
- **Silver + gold are dbt models** — this is what makes derivations *explainable* (a guardrail):
  - `stg_*` (staging): type/rename/parse bronze → the clean forms in `03-schema.md`.
  - `dim_carrier` (SCD-2), `fct_inspection`, `fct_violation` (with `code_system`), `fct_crash`.
  - `mart_carrier_profile`, `mart_carrier_monthly_metric`, `ref_national_aggregate`.
- **dbt tests enforce honesty:** not-null on keys, accepted-values on `status`/`preventability`,
  relationship tests to `carrier_entity`, and a custom test that the `data_sufficient` guard is set
  wherever a metric is exposed. Failing tests block promotion to `status='active'`.

---

## 5. Observability & data-quality gates
- Row-count deltas vs. prior snapshot (a 50% drop = likely truncated file → quarantine).
- Null-rate tracking per critical column (e.g. we now *expect* ~60% null `mcs150_date` — alert if it
  swings, which would signal a schema change).
- Quarantine table + alert on any `status='quarantined'`.
- Every gold number traceable to `source_snapshot` for audit.

---

## 6. Open items
- [ ] Add Socrata pagination + app token to the loader; do a full census pull.
- [x] Prove a **second source (inspections)** through the same flow — DONE: `pipeline/ingest_events_poc.py`
      proved parent/child integrity, natural-key upsert + correction-wins, date-key pruning, code_system
      tagging, idempotency. See `05-event-ingestion-proof.md`.
- [ ] Stand up Postgres + PostGIS locally; port the SQLite PoC to `COPY`-based loads.
- [ ] Scaffold the dbt project (`stg_`/`dim_`/`fct_`/`mart_` layout above).
- [ ] Wire quarantine alerting.

**Next likely step:** either scaffold Postgres + dbt for real, or run the inspections source through
the PoC flow to prove the event-table (partition + upsert) path before generalizing.
