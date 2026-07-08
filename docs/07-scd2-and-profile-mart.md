# SCD-2 History + Carrier Profile Mart

> **Status:** Proof record, 2026-07-07. Deepens the data layer: proves Type-2 history on the carrier
> dimension and builds the profile page's read model on top of it. All green.

---

## 1. SCD Type-2 — proven (`pipeline/scd2_carrier_poc.py`)

Loaded two census snapshots into the `carrier` table with hash-based change detection.

- **Snapshot 1** (`valid_from 2026-05-01`): 400 real carriers (those that have inspections) → 400 inserts.
- **Snapshot 2** (`valid_from 2026-06-01`): a **controlled** set of changes → **5 inserts, 30 changed,
  370 unchanged** (exactly as designed).

Result:
```
total versions=435   current=405   historical=30   carriers w/ >1 version=30
```
The math is the whole point: 400 originals + 30 new versions (for changed carriers) + 5 new carriers
= 435 rows; 405 current (400 + 5 new); 30 closed historical rows.

**Change history for a real carrier (USDOT 536, a Memphis fleet):**
```
power_units=1106  city='MEMPHIS'          valid 2026-05-01..2026-06-01  current=False
power_units=1131  city='MEMPHIS (moved)'  valid 2026-06-01..now         current=True
```

**Point-in-time ("as of") queries** return the correct version per date:
```
as of 2026-05-15 -> power_units=1106      as of 2026-06-15 -> power_units=1131
```

**How it works:** for each incoming carrier we hash the tracked attributes (name, address, size,
rating, mcs150_date, …). New usdot → insert a current version. Same hash → no-op. Different hash →
close the old version (`valid_to`, `is_current=false`) and insert a new current one. This is the
mechanism a real monthly census feed exercises; only the *source* of snapshot 2 is synthetic here
(historical monthly files aren't downloadable), the logic is identical.

*Production alternative:* dbt's native `snapshot` feature implements the same SCD-2 pattern with less
code; we hand-rolled it to match `db/schema.sql` exactly and keep the logic transparent (a guardrail).

---

## 2. Carrier profile mart (`dbt/models/marts/mart_carrier_profile.sql`)

One row per **current** carrier — the profile page's hot read model. Joins current SCD-2 carrier
attributes to rolled-up inspection + violation activity.

- **405 rows; 400 have real inspection data** (we deliberately fetched census for carriers that appear
  in the inspection sample, so the join is populated rather than empty).
- Real carriers land correctly — e.g. **SWIFT TRANSPORTATION (USDOT 54283)**, J.B. Hunt, Werner, Prime,
  Walmart Transportation — each with `insp_count`, `veh_oos_rate`, `drv_oos_rate`, and `data_sufficient`.
- Splits freshness into `census_as_of` (self-reported, from `mcs150_date`) vs `events_through` (last
  inspection date) — powering the honest dual-date badges from the profile spec.
- `safety_rating` left null = "not rated" (the default state, by design).
- `data_sufficient` (≥5 inspections) is precomputed so the UI can't show a trend built on noise.

**Real sample rows:**
```
usdot   st  rate insp vehOOS%  name
54283   AZ  S      11    9.1   SWIFT TRANSPORTATION COMPANY O...
 3706   MO  S      11    9.1   NEW PRIME INC
80806   AR  S      10   10.0   J B HUNT TRANSPORT INC
63585   AR  S      10    0.0   WAL-MART TRANSPORTATION LLC
53467   NE  S       7   14.3   WERNER ENTERPRISES INC
```

---

## 3. dbt project state
`dbt run` → **5 models** (3 staging views: `stg_inspection`, `stg_carrier`, `stg_violation`;
2 marts: `mart_carrier_monthly_metric` = 1,691 rows, `mart_carrier_profile` = 405 rows).
`dbt test` → **13/13 pass** (not_null + unique on grains, not_null on the `data_sufficient` guard).

---

## 4. Honest caveats
- **Snapshot 2 is synthetically perturbed** — the SCD-2 *mechanism* is fully real; only the second
  month's changes were injected (no historical monthly file to download). A real feed behaves identically.
- **No crash data yet** — the profile mart has inspection + violation rollups but not crashes
  (crashes aren't loaded). Add a crash source + `fct_crash` to complete the safety picture.
- **`code_system` still placeholder** (`fmcsa_current`); the legacy-950 → 2026-116 crosswalk is unbuilt.
- **No geocoding** — `phy_geom` null, so map features remain future work.
- **Sample scale** — 405 carriers, not the full population.

---

## 5. Recommended next steps
1. Load a **crash** source and add `stg_crash` + crash rollups to `mart_carrier_profile`.
2. Build the **`glossary`** table + seed content (education is a core feature).
3. Add `accepted_values` / source-freshness dbt tests.
4. Then: build the **profile page** against `mart_carrier_profile` — now backed by real, tested data
   (Swift 54283 is ready to be the first live profile).
