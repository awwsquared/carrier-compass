# Carrier Compass

An **educational / portfolio project** that turns public U.S. commercial-trucking safety data
(FMCSA / DOT) into honest, understandable carrier profiles — safety records, out-of-service rates,
crashes, and **fleet-size-adjusted** crash rates — built on a real data-engineering pipeline.

> ⚠️ **Disclaimer.** This is an educational project. It is **not affiliated with FMCSA or any
> carrier**, and it is **not** official safety data or advice. All data comes from public,
> public-domain FMCSA records and may be incomplete or out of date. For official records, see
> [SAFER](https://safer.fmcsa.dot.gov/). A crash appearing in a carrier's record does **not** imply
> the carrier was at fault.

---

## What it does

- Ingests real FMCSA data (census, roadside inspections, violations, crashes) into a partitioned
  PostgreSQL + PostGIS warehouse using a **bronze → silver → gold** (medallion) pipeline.
- Models it with **dbt** (tested staging + marts), including **SCD Type-2** history on carriers.
- Generates static, indexable **carrier profile pages** and a **searchable directory**.
- Computes **exposure-normalized** metrics (crashes per 100 power units) so large and small fleets
  compare fairly — the core "derived insight over raw data" idea.

Everything here runs at **sample scale** (a few hundred carriers, ~16k crashes, ~2k inspections) —
enough to prove the mechanisms end-to-end. See `PROJECT_CHARTER.md` and `docs/` for the full story.

## Honesty by design

The project's guiding principle: *does this help someone make a better-informed decision based on
objective evidence?* Concretely, the code enforces:

- **Facts + citation, never verdicts** about named carriers (defamation-safe).
- **Trust badges** — self-reported census fields (fleet size, drivers) are flagged as low-confidence.
- **Exposure normalization** — raw crash counts favor big fleets, so a per-power-unit rate is shown
  alongside; the denominator is self-reported, so it's labeled *directional, not exact*.
- **"Insufficient data" and "not rated"** are first-class states, not blanks.
- No CSA percentile rankings (FMCSA withholds those for freight carriers).

## Architecture

```
FMCSA Socrata / bulk data
        │  Python + COPY (idempotent, provenance-tracked)
        ▼
   BRONZE / SILVER   PostgreSQL 16 + PostGIS  (declarative partitioning, SCD-2 carriers)
        │  dbt (tested models)
        ▼
      GOLD marts  ──►  static profile pages + searchable directory (SSG/ISR pattern)
```

Production target is Next.js for the web layer; the included Python generator proves the query→render
pipeline. Stack rationale is in `docs/06-real-stack-proof.md`.

## Data sources (all public domain)

FMCSA data via the DOT Open Data Portal (`data.transportation.gov`):

| Data | Dataset |
|---|---|
| Company census | `az4n-8mr2` |
| Vehicle inspections | `fx4q-ay7w` |
| Inspection violations | `876r-jsdb` |
| Crashes (SMS input) | `4wxs-vbns` |

## Quick start

Prerequisites: **Docker**, **Python 3.11+**.

```bash
# 1. config
cp .env.example .env          # local throwaway dev credentials; edit if desired

# 2. database (isolated PostGIS on host port 5433)
cd infra && docker compose up -d && cd ..

# 3. python deps
pip install "psycopg[binary]" dbt-postgres

# 4. fetch source data into ./data  (writes JSON samples)
python pipeline/fetch/fetch_census.py
python pipeline/fetch/fetch_events.py
python pipeline/fetch/fetch_multi.py
python pipeline/fetch/fetch_census_for_events.py
python pipeline/fetch/fetch_crashes.py
python pipeline/fetch/fetch_majors.py

# 5. load bronze/silver
python pipeline/pg_stack_poc.py
python pipeline/scd2_carrier_poc.py
python pipeline/load_crashes_poc.py
python pipeline/load_majors.py

# 6. build + test gold marts
cd dbt && DBT_PROFILES_DIR="$PWD" dbt run && dbt test && cd ..

# 7. generate the static site
python web/generate_profile.py all
python web/generate_index.py
# open web/output/index.html
```

Configuration (DB connection, data dir) is read from environment variables — see `.env.example`.

## Repository layout

```
PROJECT_CHARTER.md   authoritative project overview + decisions
docs/                design + proof records (01–12)
db/schema.sql        PostgreSQL / PostGIS DDL
infra/               docker-compose for the local PostGIS stack
pipeline/            ingestion (bronze/silver) + fetchers
dbt/                 dbt project (staging + marts + tests)
web/                 static profile-page + directory generators
```

## Limitations (stated plainly)

- **Sample scale**, not the full ~600k-carrier population (loading that needs bulk file ingestion).
- **Self-reported denominators** (power units, driver counts) are unreliable; rates are directional.
- **No insurance data** — FMCSA insurance requires the QCMobile API (a Login.gov key); authority
  status is derived from census docket codes instead.
- **Entity resolution is unsolved** — a carrier's multiple USDOTs / holding-company structure (e.g.
  outsourced private fleets) are not yet linked.

## License / data

Code is provided for educational purposes. FMCSA source data is U.S. Government public domain.
This project is independent and not endorsed by or affiliated with FMCSA or any carrier.
