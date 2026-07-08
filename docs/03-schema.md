# Database Schema — Carrier Compass

> **Status:** Living document. First draft, 2026-07-07.
> **Purpose:** The data model, derived directly from the profile spec's field inventory
> (`02-flagship-profile-spec.md` §6). Written as a **teaching artifact** — the reasoning matters
> more than the exact DDL, which will be refined against real FMCSA files.
> **Engine:** PostgreSQL 15+ with the PostGIS extension.

---

## 1. Architecture: three layers + reference + ops

We use a **medallion (bronze → silver → gold)** layering. This is the single most important
structural decision, and it exists to serve two hard constraints we already know about:

- **MOTUS is breaking source schemas in 2026** (`01-data-source-inventory.md` §1) — so we must be able
  to *re-derive everything* from untouched raw data after a format change.
- **We publish freshness honestly** — so every fact must trace to the exact snapshot it came from.

```
  FMCSA files / API
        │  (idempotent load, no transforms)
        ▼
  BRONZE  raw_*            immutable, append-only, columns ≈ source, + snapshot_id
        │  (dbt: clean, type, dedupe, entity-resolve)
        ▼
  SILVER  carrier, inspection, violation, crash, authority, insurance, safety_rating
        │  (dbt: aggregate, roll up, precompute guards)
        ▼
  GOLD    carrier_profile, carrier_monthly_metric, national_aggregate   ← powers the UI fast
```

- **Bronze** is the vault. Never edited. If a transform is wrong, or MOTUS changes a column, we fix the
  logic and rebuild silver/gold from bronze — no data loss.
- **Silver** is the clean, normalized truth: one well-typed, deduplicated, entity-resolved model.
- **Gold** is denormalized *for reads* — the profile page hits `carrier_profile` and
  `carrier_monthly_metric`, not a 6-table join.
- **Reference** tables (versioned codes, crosswalk, glossary, national aggregates) and **ops** tables
  (`source_snapshot`, `correction_report`) sit alongside.

**How dbt maps:** bronze = raw loads (Python/`COPY`); silver + gold = dbt models (versioned, tested,
documented). This is what makes our scoring/derivations *explainable* — every gold number has SQL lineage.

---

## 2. The four load-bearing decisions

### Decision 1 — Provenance is a first-class column, everywhere

Because we promise honest freshness, **every fact-bearing row carries `source_snapshot_id`.** One
table records every file we ingest:

```sql
create table source_snapshot (
  snapshot_id     bigint generated always as identity primary key,
  source_system   text not null,      -- 'mcmis_census' | 'inspection' | 'crash' | 'li' | 'qcmobile'
  snapshot_date   date not null,      -- the data's "as of" date
  schema_version  text not null,      -- e.g. 'census_v2026_04' — tracks MOTUS breaks explicitly
  source_uri      text,
  file_checksum   text,               -- sha256 → idempotent re-ingest (skip if already loaded)
  row_count       integer,
  status          text not null default 'ingesting',
                  -- ingesting | validated | quarantined | active | superseded
  ingested_at     timestamptz not null default now(),
  notes           text,
  unique (source_system, snapshot_date, schema_version)
);
```

**Why this shape:** `file_checksum` makes ingestion idempotent (safe to re-run). `status` lets us
**quarantine** a file that fails schema validation instead of poisoning the warehouse — critical given
MOTUS. `schema_version` means a 2025 census file and a 2026 MOTUS census file coexist honestly.
Everything downstream can answer "as of when?" and "from which file?" for any value on the page.

### Decision 2 — Violation codes are versioned, with a crosswalk

FMCSA collapsed 950+ codes into ~116 groups in 2026. If we store a bare `violation_code`, any trend
chart that spans the change **silently lies**. So the code system is part of the key:

```sql
create table violation_code (           -- reference, versioned
  code_system     text not null,        -- 'legacy_950' | 'sms_2026_116'
  code            text not null,
  description     text,
  basic_category  text,                 -- Unsafe Driving, Vehicle Maint, HOS, ...
  default_severity numeric,
  valid_from      date,
  valid_to        date,
  primary key (code_system, code)
);

create table violation_code_crosswalk (  -- reference: map legacy → new
  legacy_code     text not null,
  new_code        text not null,
  new_group       text,
  notes           text,
  primary key (legacy_code, new_code)
);
```

Each `violation` row stores both its raw `violation_code` **and** the `code_system` it was reported
under. Trends spanning the 2026 boundary either resolve through the crosswalk to a common taxonomy, or
are segmented — never silently mixed. This is also why the profile can honestly say "methodology
changed here."

### Decision 3 — Time series: narrow gold table now, not TimescaleDB yet

The sparklines and trends need monthly values per carrier. Two options:

- **Wide** (`carrier_monthly_metric(usdot, month, veh_oos, drv_oos, unsafe_measure, …)`) — fast to read,
  but every new metric is a schema migration, and most cells are sparse.
- **Narrow / tall** (one row per carrier × month × metric) — flexible, chart-friendly, add metrics
  without migrations.

We choose **narrow** for the gold time series:

```sql
create table carrier_monthly_metric (
  usdot           integer not null,
  month           date not null,          -- first day of month
  metric_key      text not null,          -- 'veh_oos_rate' | 'vehicle_maint_measure' | 'crash_count' | ...
  metric_value    numeric,
  data_sufficient boolean not null,       -- the insufficient-data guard, PRECOMPUTED here
  computed_from_snapshot_id bigint references source_snapshot,
  primary key (usdot, month, metric_key)
);
```

**Why not TimescaleDB?** Our cadence is *monthly snapshots*, not high-frequency streams. ~600k carriers
× 12 months × ~20 metrics ≈ 144M rows/year — comfortably handled by native Postgres partitioning + the
composite PK. Timescale earns its keep on high-ingest time series (telematics/ELD); adopting it now
would be complexity without payoff. Revisit only if we ingest streaming data later.

Note `data_sufficient` is stored, not computed at render time — the "not enough data to show a trend"
guard (a legal-safety + honesty requirement) is baked into the data, so the UI can't accidentally
skip it.

### Decision 4 — Entity resolution: a stable key, SCD-2 attributes, factual successors

Carriers change names/addresses/size, and bad carriers "reincarnate" under new USDOT numbers. We
separate the **durable identity** from its **changing attributes**:

```sql
create table carrier_entity (            -- durable spine; events point here
  usdot           integer primary key,
  first_seen      date,
  last_seen       date,
  possible_successor_usdot integer references carrier_entity(usdot)  -- reincarnation: FACTUAL, nullable
);

create table carrier (                    -- SCD Type-2: attribute history
  carrier_sk      bigint generated always as identity primary key,
  usdot           integer not null references carrier_entity,
  legal_name      text,
  dba_name        text,
  entity_type     text,
  operation_type  text,
  phy_state       char(2),
  phy_geom        geography(Point,4326),  -- HQ, for later mapping
  power_units     integer,                -- 🔴 self-reported (MCS-150)
  drivers         integer,                -- 🔴 self-reported (MCS-150)
  mcs150_date     date,                   -- age of the self-report = the trust signal we surface
  parent_entity   text,                   -- corporate family (e.g. Knight-Swift); reference-sourced early
  valid_from      date not null,
  valid_to        date,                   -- null = current version
  is_current      boolean not null default true,
  row_hash        bytea,                  -- change detection between snapshots
  source_snapshot_id bigint references source_snapshot,
  unique (usdot, valid_from)
);
create index carrier_current_idx on carrier (usdot) where is_current;
```

**Why this split:** events (inspections, crashes) belong to the *carrier entity*, not to a particular
census version — so they FK to `carrier_entity(usdot)`, a stable key that never churns. Attribute
history lives in the SCD-2 `carrier` table (a new row only when something changes, detected via
`row_hash`), so we can answer "what was this carrier's address in 2024?" `possible_successor_usdot`
lets us *factually* note a likely reincarnation link without asserting wrongdoing — descriptive, not
defamatory (legal guardrail §1.1 of the profile spec).

---

## 3. Table catalog (silver events + statuses)

Representative DDL — selected columns; the full column mapping happens against real files (an
`01-data-source-inventory.md` action item). Event tables are **range-partitioned by date**.

```sql
create table inspection (
  inspection_id   bigint primary key,     -- FMCSA report number (natural, unique)
  usdot           integer not null references carrier_entity,
  insp_date       date not null,
  report_state    char(2),
  level           smallint,               -- inspection level 1–6
  vehicle_oos     boolean,
  driver_oos      boolean,
  violation_count smallint,
  insp_geom       geography(Point,4326),
  source_snapshot_id bigint references source_snapshot
) partition by range (insp_date);         -- e.g. yearly partitions

create table violation (
  violation_id    bigint generated always as identity primary key,
  inspection_id   bigint not null references inspection,
  usdot           integer not null,       -- denormalized for fast per-carrier rollups
  viol_date       date not null,          -- copied from inspection to enable partitioning
  violation_code  text not null,
  code_system     text not null,          -- Decision 2
  basic_category  text,                   -- resolved via crosswalk
  is_oos          boolean,
  severity_weight numeric,
  source_snapshot_id bigint references source_snapshot
) partition by range (viol_date);

create table crash (
  crash_id        bigint primary key,
  usdot           integer not null references carrier_entity,
  crash_date      date not null,
  report_state    char(2),
  severity        text,                   -- 'fatal' | 'injury' | 'tow'
  fatalities      smallint,
  injuries        smallint,
  tow_away        boolean,
  preventability  text,                   -- 'preventable'|'not_preventable'|'undetermined'|'not_reviewed'
  crash_geom      geography(Point,4326),
  source_snapshot_id bigint references source_snapshot
) partition by range (crash_date);

create table authority (
  usdot           integer not null references carrier_entity,
  authority_type  text,                   -- common | contract | broker
  status          text,                   -- active | inactive | revoked | pending
  effective_date  date,
  source_snapshot_id bigint references source_snapshot
);

create table insurance (
  usdot           integer not null references carrier_entity,
  form_type       text,                   -- BIPD | cargo | bond
  bipd_required   integer,
  bipd_on_file    integer,
  insurer         text,
  coverage_from   date,
  coverage_to     date,
  status          text,
  source_snapshot_id bigint references source_snapshot
);

create table safety_rating (
  usdot           integer not null references carrier_entity,
  rating          text,                   -- Satisfactory | Conditional | Unsatisfactory
  rating_date     date,
  review_type     text,
  source_snapshot_id bigint references source_snapshot
);
```

**Note on "Not rated":** most carriers have *no* `safety_rating` row at all. The profile treats the
absence as the default state — the query is a `LEFT JOIN`, and "Not rated" is normal, not an error.

---

## 4. Gold marts (read models)

```sql
create table carrier_profile (            -- one row per current carrier; the page's hot path
  usdot            integer primary key references carrier_entity,
  legal_name       text,
  dba_name         text,
  parent_entity    text,
  phy_state        char(2),
  authority_status text,
  insurance_on_file boolean,
  safety_rating    text,                  -- null = not rated
  power_units      integer,
  drivers          integer,
  census_as_of     date,                  -- freshness of self-reported fields
  events_through   date,                  -- freshness of inspection/crash data
  insp_count_24mo  integer,
  crash_count_24mo integer,
  veh_oos_rate     numeric,
  drv_oos_rate     numeric,
  refreshed_at     timestamptz
);

create table national_aggregate (         -- reference: the OOS national-average markers
  month           date not null,
  metric_key      text not null,
  segment         text not null,          -- 'all' | 'fleet_500_plus' | ...
  value           numeric,
  primary key (month, metric_key, segment)
);
```

`carrier_profile` is rebuilt by dbt each snapshot cycle. Splitting the freshness of self-reported vs
event data into two columns (`census_as_of`, `events_through`) is what powers the honest dual-date
badges in the header.

---

## 5. Reference + ops tables

```sql
create table glossary (                   -- the education layer is a first-class feature
  term            text primary key,
  short_def       text,
  long_def        text,
  category        text
);

create table correction_report (          -- "Report a correction" seed + good-faith mitigation
  report_id       bigint generated always as identity primary key,
  usdot           integer references carrier_entity,
  page_section    text,
  message         text,
  contact         text,
  status          text not null default 'open',
  created_at      timestamptz not null default now()
);
```

---

## 6. Trust levels — a convention, not a column

The 🟢/🟡/🔴 trust badges are **determined by source**, not stored per row, to avoid redundancy:

| Trust | Source | Examples |
|---|---|---|
| 🟢 verified event | inspection, crash, L&I | inspection counts, OOS, authority, insurance |
| 🟡 caution | crash (fault), derived | crash counts (fault not implied) |
| 🔴 self-reported | census / MCS-150 | power units, drivers |

The one per-row exception is `mcs150_date` — the *age* of the self-report is itself a data point we
surface. A small mapping in the app (source → trust level) drives the badges.

---

## 7. Indexing & partitioning summary
- **Event tables** (`inspection`, `violation`, `crash`): range-partition by date; index `(usdot, <date>)`.
- **`carrier`**: partial index on `(usdot) where is_current` for the common lookup.
- **`carrier_monthly_metric`**: composite PK `(usdot, month, metric_key)` serves chart queries directly.
- **Search** (name/DOT/MC): Postgres `pg_trgm` GIN index on names + btree on `usdot`/`mc` — no
  Elasticsearch until faceted search demands it.
- **PostGIS**: GiST indexes on `*_geom` columns, added when mapping features land (Phase 2).

---

## 8. Reality check — validated against real FMCSA data (2026-07-07)

Ran `pipeline/ingest_census_poc.py` against a real 500-row sample of the Socrata Company Census
(`az4n-8mr2`, 147 columns). Findings that **correct or confirm** the model above:

- **Business key is `dot_number`, not `usdot`.** Silver transform renames it; `carrier_entity(usdot)`
  stands. Confirmed a stable integer key.
- **Carriers have up to 3 dockets** (`docket1/2/3` + `*prefix` + `*_status_code`), not one MC number.
  → add child table `carrier_docket(usdot, seq, prefix, number, status)`; drop the single-`mc` assumption.
- **Drivers is several fields:** `total_drivers`, `total_cdl`, `driver_inter_total`,
  `total_intrastate_drivers`, `avg_drivers_leased_per_month`. `carrier.drivers` maps to `total_drivers`;
  keep the granular ones for later.
- **Safety rating is in the census file** (`safety_rating` e.g. `'S'`, `safety_rating_date`,
  `review_type/date`). We can populate `safety_rating` from census now; values are **coded** → needs a
  code lookup. Still model it as its own silver table keyed by `usdot`.
- **Reincarnation fields exist:** `prior_revoke_flag`, `prior_revoke_dot_number` → feed
  `carrier_entity.possible_successor`. **Caveat found in data:** the sampled revoked row's
  `prior_revoke_dot_number` equalled its *own* DOT — so this can mean "this DOT was previously
  revoked/reinstated," not always "successor of a different carrier." Verify semantics before wiring.
- **Cargo is ~30 boolean `crgo_*` flags**; equipment is an `own/trm/trp` × vehicle-class grid.
  → normalize cargo into `carrier_cargo(usdot, cargo_type)` on transform; defer equipment detail.
- **Socrata omits null keys in JSON** → schema discovery MUST use the metadata endpoint
  (`/api/views/{id}.json`), never row sampling; transforms must use defensive `.get()`. Everything
  arrives as strings; dates are `YYYYMMDD`.
- **DATA-QUALITY THESIS CONFIRMED (hard):** `mcs150_date` was **missing on 306/500 (61%)** and ranged
  back to **2001**. This is the strongest possible justification for red trust badges, dual as-of
  dating, and using inspection volume (not self-reported size) as the activity signal.

> **Event tables validated (2026-07-07):** `pipeline/ingest_events_poc.py` ran the real inspection
> (`fx4q-ay7w`) + violation (`876r-jsdb`) sources. Confirmed: `inspection_id` / `insp_violation_id`
> are stable unique keys (0 orphans); `change_date` drives correction-wins upserts; **violations carry
> no `dot_number`/`insp_date`** so `violation.usdot` + date must be joined from the parent inspection
> in silver. Full findings: `05-event-ingestion-proof.md`.

## 9. Open items (resolve against real data)
- [x] Map real census columns → model (done for census).
- [x] Map real inspection/violation columns → model (done; see `05-event-ingestion-proof.md`).
- [x] Confirm inspection/violation natural keys unique (proven: 0 orphans in sample).
- [ ] Enrich `violation.usdot` + `viol_date` from parent inspection in the silver transform.
- [ ] Verify `prior_revoke_dot_number` semantics (self-reference vs successor).
- [ ] Build a `safety_rating` code lookup (`S` = Satisfactory, etc.).
- [ ] Build the `violation_code` + crosswalk reference data (legacy 950 → 2026 116).
- [ ] Decide partition granularity (yearly vs monthly) from real row counts.
- [ ] Define the metric_key catalog for `carrier_monthly_metric`.
- [ ] Seed `glossary` from the educational content plan.

**Next doc:** `04-ingestion-pipeline.md` — how bronze gets loaded idempotently, validated against
`schema_version`, and quarantined on mismatch; then the dbt project structure for silver/gold.
