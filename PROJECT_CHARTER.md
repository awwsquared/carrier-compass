# Carrier Compass — Project Charter

> Supersedes the original `Rough_Draft_Brainstorm.md`. This is the authoritative technical
> document; the detailed design work lives in `docs/`. Last updated 2026-07-07.

---

## 1. What this is

An **educational / portfolio programming project** that turns public U.S. commercial-trucking
safety and compliance data (FMCSA / DOT) into **honest, understandable carrier profiles** — trends,
plain-language summaries, and clearly-explained metrics — for an industry the author is passionate
about.

The point is twofold: **build real data-engineering craft end-to-end**, and produce something
**genuinely useful and unusually honest** about carrier safety. It is *not* a commercial product and
must never present itself as authoritative advice.

**Guiding principle (unchanged from the original brief):**
> Every feature must answer: *"Does this help someone make a better-informed decision about a
> trucking carrier based on objective evidence?"* If not, reconsider or remove it.

**What changed from the rough draft:** the original imagined a Bloomberg-terminal commercial venture.
We've deliberately narrowed to an educational build, dropped the monetization/B2B/competitive agenda,
promoted the **educational features to core**, and adopted hard **legal-safety guardrails** (§4).

---

## 2. Who it's for

New and experienced CDL drivers, owner-operators, researchers, students, and transportation
journalists — anyone who benefits from public carrier-safety data made legible. (The original brief's
recruiter/insurer/fleet-manager *commercial* audiences are out of scope for this educational build.)

---

## 3. What the data can — and cannot — tell us

This honesty is the project's differentiator, so it's stated up front.

**Can (public FMCSA data):** identity, authority status, insurance on file, safety rating (when one
exists), roadside inspections + violations, out-of-service events, crashes (with severity and, where
determined, preventability), and all of the above *as trends over time*.

**Cannot (no public data exists):** driver pay, home time, equipment age, company culture, and
**driver turnover**. The emotionally compelling "should I work here?" question is *not* answerable
from FMCSA data — so we never pretend it is. We reframe honestly: *when a carrier constantly onboards
new drivers, do its safety and compliance problems show up in the public record?*

See `docs/01-data-source-inventory.md` for the full source-by-source analysis, freshness, and
quality landmines (self-reported census, crash-fault fairness, small-carrier noise, entity resolution).

---

## 4. Legal-safety guardrails (non-negotiable)

The only real risk is **defamation** — an evaluative claim about a *named real carrier* that's wrong
or reads as an accusation. These reduce it to near-zero:

1. **Facts + citation + trend — never verdicts or advice.** State verifiable, sourced facts; let the
   reader conclude. ("Vehicle-maintenance violations per inspection rose from 3.1 to 4.2 over 24
   months (FMCSA inspections, through May 2026)" — not "you'll get a worse truck.")
2. **Public-domain data via official channels only** — bulk downloads + QCMobile API. **No scraping
   SAFER** (terms of service).
3. **Persistent educational disclaimer** on every page — not affiliated with FMCSA or any carrier;
   data as-of dates shown; official records at SAFER.
4. **No third-party logos or trademarks** — factual legal-name references only (nominative fair use).
5. **Derived scores** are allowed only as *our own* transparent, open-methodology, clearly-educational
   metrics with "insufficient data" guards — descriptive, never defamatory.
6. **Never publish FMCSA-hidden data** — property-carrier percentiles, Crash Indicator, and Hazmat
   BASICs are withheld under the FAST Act; we show the *fact of* withholding, not reconstructed values.

---

## 5. Locked product decisions

- **Flagship surface = the carrier profile page** (see `docs/02-flagship-profile-spec.md` + the
  in-session wireframe). Inverted pyramid: sourced plain-language summary on top, raw detail below.
- **Measures + trends, not rankings.** We show raw safety measures and their direction over time, plus
  a *national-average* reference (a safe aggregate, not a peer ranking). No percentile leaderboards.
- **Education is a first-class feature**, not decoration — inline explainers + a glossary.
- **Honesty mechanics are built in:** per-value trust badges (verified / caution / self-reported),
  dual freshness dates (census vs events), and "not rated" / "insufficient data" as normal states.

---

## 6. Architecture direction

Chosen for maintainability, low cost, and *learning value* — not buzzword coverage. Reasoning for
each is in the docs; summary:

| Concern | Choice | Why (short) |
|---|---|---|
| System of record | **PostgreSQL 15+ / PostGIS** | Relational fit; PostGIS ready for later mapping |
| Modeling layers | **Bronze → Silver → Gold (dbt)** | Re-derivable after MOTUS breaks; explainable lineage |
| Transforms / scoring | **dbt** (versioned, tested) | Transparent, testable, documented — matches guardrails |
| Analytics / backfill | **DuckDB** | Cheap, fast columnar work on event tables |
| Orchestration | **cron / Dagster** (not Airflow/Kafka) | Cadence is monthly batch, not streaming |
| Web app | **Next.js (SSR/ISR)** | Fast, indexable, linkable profile pages |
| Search | **Postgres FTS / `pg_trgm`** first | ~600k carriers doesn't need Elasticsearch yet |
| Maps (Phase 2) | **MapLibre + OSM** | Cost control vs Mapbox at scale |
| "AI" (later) | LLM explaining *our computed facts* w/ citations | Descriptive, guard-railed; resist speculative ML |

Data-model detail (medallion layering; provenance, versioned violation codes, monthly time series,
entity resolution) is in `docs/03-schema.md`.

---

## 7. Scope

**In (MVP):** ingestion of census + inspections + violations + crashes + authority/insurance;
the flagship profile page; measures + trends; education/glossary; honesty mechanics.

**Deferred (post-MVP, priority TBD):** maps/GIS, carrier-vs-carrier comparison, radar charts,
derived scoring model, forecasting/ML, reviews/UGC. The full original brainstorm is preserved in
Appendix A so no idea is lost — but nothing there ships until the honest core does.

---

## 8. Roadmap

1. **Foundations** ✅ — data-source inventory, profile spec, schema, ingestion pipeline docs.
2. **Ingest + model** ✅ *(proven on real stack)* — bronze/silver loaded via COPY on Postgres+PostGIS;
   gold marts built + tested in dbt; validated against real FMCSA census, inspection, and violation data.
   SCD-2 carrier history proven; crashes loaded (8,810, severity + preventability); profile mart now
   covers inspections + violations + crashes for real carriers (Swift 54283, Schneider 264184).
   dbt: 6 models, 14/14 tests. Remaining: glossary seed, code crosswalk, geocoding, scale/backfill,
   exposure-normalized scoring.
3. **Profile page** ✅ *(built)* — `web/generate_profile.py` renders real, indexable static profile
   pages from the gold marts (Swift, Schneider), enforcing every legal guardrail + honesty state.
   Next: L&I (authority/insurance), national averages, exposure-normalized metrics, glossary, then Next.js.
3. **Profile page.** Build the flagship page against gold marts, with all honesty mechanics.
4. **Education layer.** Glossary + inline explainers.
5. **Then choose one** deferred capability (likely trends deepening or a transparent educational score).

---

## 9. Document index
- `PROJECT_CHARTER.md` — this file (authoritative overview).
- `docs/01-data-source-inventory.md` — what data exists, freshness, licensing, quality, limits.
- `docs/02-flagship-profile-spec.md` — the profile page: legal guardrails, section-by-section, states.
- `docs/03-schema.md` — Postgres/PostGIS data model + four load-bearing decisions + reality check.
- `docs/04-ingestion-pipeline.md` — ingestion flow, proven end-to-end; scaling + dbt layout.
- `docs/05-event-ingestion-proof.md` — event PoC results: integrity, upsert/correction-wins, findings.
- `docs/06-real-stack-proof.md` — Postgres 16 + PostGIS + dbt, proven end-to-end (all green).
- `docs/07-scd2-and-profile-mart.md` — SCD-2 carrier history + mart_carrier_profile, proven (all green).
- `docs/08-crash-ingestion.md` — crash source + complete safety profile (inspections+violations+crashes).
- `docs/09-profile-page.md` — flagship profile page built + rendered from real data (Swift, Schneider).
- `docs/10-authority-and-lni.md` — real authority status from census; insurance gap (needs QCMobile key).
- `docs/11-directory-page.md` — searchable/sortable carrier directory linking to 400 profile pages.
- `web/generate_profile.py` — static profile-page generator (SSG/ISR pattern) over the gold marts.
- `web/generate_index.py` — searchable carrier directory generator (432 carriers).
- `docs/12-exposure-and-majors.md` — exposure-normalized crash rates + 32 major named carriers.
- `pipeline/load_majors.py` — loads major named carriers (UPS, Amazon, Crete, …) + their crashes.
- `db/schema.sql` — production PostgreSQL/PostGIS DDL (partitioned events, SCD-2 carrier, provenance).
- `infra/docker-compose.yml` — isolated PostGIS dev DB (host port 5433).
- `dbt/` — dbt-postgres project (silver → gold marts, with tests).
- `pipeline/ingest_census_poc.py` · `ingest_events_poc.py` — SQLite proofs (census + events).
- `pipeline/pg_stack_poc.py` — real-stack loader + proofs (COPY, partition pruning, PostGIS, upsert).
- `pipeline/scd2_carrier_poc.py` — SCD-2 proof: two census snapshots, change detection, as-of history.
- `pipeline/load_crashes_poc.py` — crash loader: DD-MON-YY dates, dynamic partitions, severity/preventability.

---

## Appendix A — Original brainstorm (preserved backlog)

The rough draft's full feature vision, kept for reference. Treat as an idea backlog, not a plan;
everything here is subject to §1's guiding principle and §4's guardrails.

- **Profile fields:** USDOT/MC, HQ, fleet size, power units, driver count, years in operation,
  operating authority, cargo types, operating regions, hazmat authority, website, contact, insurance
  status, authority status, OOS history, inspection history, crash history, safety rating, trends.
- **Safety dashboard:** crash/fatal/injury/tow rates; vehicle + driver inspections; OOS %; violations
  by BASIC (unsafe driving, HOS, controlled substances, maintenance, driver fitness, lighting, brakes,
  cargo securement, hazmat); trends; national percentile*; peer comparison*; industry averages.
  *(\*ranking/percentile items constrained by §4 — national averages OK, peer leaderboards not.)*
- **Company Health Score dimensions:** safety, compliance, operational stability, inspection
  performance, maintenance quality, growth, reliability, transparency, driver risk, overall — all
  explainable, no black box. *(Deferred; must follow §4.5.)*
- **Dashboard:** executive overview, charts, historical trends, inspection/crash timelines, violation
  heatmaps, peer comparison, radar charts, scorecards, maps, filtering, saved comparisons, export,
  dark mode.
- **Geographic intelligence:** HQ, operating regions, crash density, inspection locations, state
  performance, violation hotspots, regional comparisons, GIS layers.
- **Search:** name, USDOT, MC, state, city, cargo type, fleet size, safety rating, inspection score,
  crash frequency, operating authority, hazmat.
- **Comparison:** A-vs-B inspection history, crash rates, safety trends, fleet growth, violation
  categories, OOS rates, radar, historical charts.
- **Analytics:** trend forecasting, growth prediction, violation forecasting, risk scoring, cluster
  analysis, peer grouping, regional benchmarking, anomaly detection, lifecycle analysis.
- **Educational:** explain FMCSA terminology, inspections, CSA BASICs, violations, OOS orders,
  authority status, insurance filings, scoring. *(Promoted to core, §5.)*
- **AI opportunities:** NL search, report summaries, violation explanations, comparisons, QA, risk
  explanation, forecasting, report generation. *(Constrained to descriptive + cited, §4.1.)*
- **Future expansion (long tail):** broker/shipper/warehouse/truck-stop ratings, parking, fuel prices,
  weigh-station intel, road restrictions, weather, equipment reliability, salary/recruiting analytics,
  freight-lane intelligence.
- **Constraints (retained):** accuracy, transparency, source attribution, explainable scoring,
  scalability, fast search, excellent visualizations, historical trends, maintainability, low cost,
  accessibility, privacy, modular architecture.
