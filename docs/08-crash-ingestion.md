# Crash Ingestion + Complete Safety Profile

> **Status:** Proof record, 2026-07-07. Adds the third event source (crashes) and completes the
> safety picture in `mart_carrier_profile`. All green.

---

## 1. Source: SMS Input - Crash (`4wxs-vbns`, 22 cols)

Loaded via `pipeline/load_crashes_poc.py`. **8,810 real crashes** for carriers in our sample.

New data-format wrinkles this source forced (each now handled):
- **`report_date` is `DD-MON-YY`** (e.g. `26-SEP-25`) — a *third* date format after YYYYMMDD and
  `YYYYMMDD HHMM`. Parsed with `%d-%b-%y`.
- **`tow_away` / `hazmat_released` are `'true'/'false'`** strings; `not_preventable` is `'true'`/null.
- **No `change_date`** → crashes upsert on natural key `(report_number, report_seq_no)` with
  `ON CONFLICT DO NOTHING` (idempotent), *without* the correction-wins guard the other events use.
- Unlike violations, crashes **do** carry `dot_number`, so no parent-join enrichment needed.

Derived fields: `severity` (fatal | injury | tow) and `preventability` (not_preventable | not_reviewed).

---

## 2. What was proven

| Property | Result |
|---|---|
| Load | 8,810 crashes via COPY → staging → upsert |
| **Dynamic partitioning** | 25 monthly partitions created **from the data's actual date range** (2024-05 … 2026-05) — the pg_partman pattern, automated |
| Partition pruning | a Jan-2025 query touched only `crash_2025_01` |
| Severity | 5,701 tow · 2,868 injury · **241 fatal** |
| Preventability | 6,903 `not_reviewed` · **1,907 `not_preventable`** (real FMCSA Crash Preventability Determination data) |

Top carriers by crash count are the expected megafleets — **Schneider National (704, 10 fatal)**,
Prime, Old Dominion, US Xpress — i.e. exactly the high-volume carriers this project cares about.

---

## 3. Complete safety profile (`mart_carrier_profile`)

Added `stg_crash` + crash rollups to the profile mart. It now carries, per current carrier:
inspections, violations, **and** crashes broken out by severity plus `crashes_not_reviewed`
(the "a crash here does not imply fault" context the profile spec requires).

Real rows:
```
name                     insp crash fatal injury notReviewed
SCHNEIDER NATIONAL         3   704    10    234        661
NEW PRIME INC             11   666    19    203        485
GREENWOOD MOTOR LINES      2   584    17    190        456
OLD DOMINION FREIGHT       2   458    14    143        349
US XPRESS INC              5   395    12    120        282
```

**dbt now:** 6 models (4 staging views + 2 marts), **14/14 tests pass**. The profile page's read model
is now complete enough to build the full safety dashboard against.

---

## 4. Honest caveats
- **Crash-count context matters:** raw crash counts favor big fleets (more trucks = more crashes). A fair
  profile must normalize (per power-unit / per mile / per inspection) — a scoring-methodology task, not
  done here. Showing raw counts without denominators would mislead, so the page must pair them with
  exposure and the "fault not implied" framing.
- **No `change_date`** on crashes → we can't distinguish a corrected crash record from a replay; we rely
  on snapshot recency. Production should track which snapshot last touched a row.
- **Sample scale** — 8,810 crashes for ~400 carriers, not the national corpus.
- `crash_geom` still null (no geocoding yet).

---

## 5. Data layer status
Three event sources (inspections, violations, crashes) + census with SCD-2 history, all on
Postgres/PostGIS, all flowing through tested dbt models into a complete carrier profile read model.
**The data layer is now rich enough to build the profile page** (Swift 54283 or Schneider 264184 as
first live profiles). Remaining data tasks (lower priority): glossary seed, code_system crosswalk,
geocoding, scale/backfill, exposure-normalized scoring.
