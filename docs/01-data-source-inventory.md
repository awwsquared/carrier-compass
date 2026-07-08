# Data Source Inventory — Carrier Compass

> **Status:** Living document. First draft, 2026-07-07.
> **Purpose:** Ground every downstream decision (schema, scoring, profile UX) in what data
> actually exists, how fresh it is, how we're allowed to use it, and how much we can trust it.
> Nothing else gets designed until this is understood.

---

## 0. How to read this document

Each source is rated on four axes that determine its usefulness to us:

- **Access** — how we get it (bulk download / API / FOIA / scrape) and what it costs.
- **Cadence** — how often it refreshes. Determines how "live" a dependent feature can honestly be.
- **License/Use** — whether we can legally aggregate, republish, and monetize derived insight.
- **Trust** — how reliable the underlying fields are. This is the axis the industry lies to itself about most.

**Trust scale:** 🟢 authoritative event data · 🟡 usable with caveats · 🔴 self-reported / stale — treat as low-confidence metadata.

---

## ⚠️ 1. The overriding risk: the ground is moving in 2026

Two facts must sit at the top of everything:

1. **MOTUS migration.** FMCSA is replacing its registration backbone with a new system (**MOTUS**) in 2026 and is modernizing the Open Data Program's architecture *and data schema* to match. Translation: the CSV/API shapes we build ingestion against **will change this year**, possibly with little notice. Our pipeline must (a) validate every incoming file against an expected schema, (b) fail loudly and quarantine rather than silently ingesting garbage, and (c) keep every raw snapshot immutably so we can re-derive history after a schema break.
   - Source: [FMCSA Open Data / Data Dissemination Program](https://www.fmcsa.dot.gov/registration/fmcsa-data-dissemination-program)

2. **2026 SMS overhaul.** FMCSA collapsed 950+ violation codes into ~116 violation groups and changed how carriers are scored. Any violation taxonomy we store must be **versioned** — a violation from 2019 and a violation from 2026 live under different code systems, and trend charts that span the change must handle the remapping explicitly or they will lie.
   - Source: [SMS Methodology PDF](https://csa.fmcsa.dot.gov/documents/smsmethodology.pdf)

**Design consequence:** source schema is *data*, not code. We version it, we validate against it, and we never assume last month's format is this month's.

---

## 2. Primary sources (Tier 1 — build against these first)

### 2.1 DOT Open Data Portal / DataHub — `data.transportation.gov`
The bulk-download workhorse. Socrata-based, so every dataset has both a **file export (CSV)** and a **SODA REST API** with filtering. This is our backbone for historical + full-population ingestion.

Key datasets:

| Dataset | Contents | Cadence | Trust |
|---|---|---|---|
| **Company Census File** | One row per registered entity: USDOT#, legal/DBA name, address, entity type, power units, drivers, cargo classifications, operation classification, MCS-150 date/mileage. | Monthly snapshot | 🔴 self-reported (MCS-150) |
| **Motor Carrier Registrations / Census Files** | Registration + authority-adjacent attributes across the population. | Monthly | 🟡 |
| **SMS Input — Motor Carrier Census Information** | The census slice as consumed by SMS scoring. Useful to mirror exactly what FMCSA scored against. | Monthly | 🟡 |
| **Inspection files** | Roadside inspection records + violations, per carrier. Event-level. | Monthly (rolling ~24 mo in SMS) | 🟢 |
| **Crash files** | State-reported CMV crashes: fatal/injury/tow-away, location, date. | Monthly | 🟢 (event) / 🟡 (fault — see §5) |

- **Access:** free, no auth for CSV export; SODA API benefits from a free app token for higher rate limits.
- **License:** U.S. federal government work — public domain. We can aggregate, transform, republish, and monetize *derived* products. (We must still attribute for trust, not for law.)
- **Links:** [Company Census File](https://data.transportation.gov/Trucking-and-Motorcoaches/Company-Census-File/az4n-8mr2) · [Motor Carrier Registrations](https://data.transportation.gov/Trucking-and-Motorcoaches/Motor-Carrier-Registrations-Census-Files/4a2k-zf79) · [SMS Input Census](https://data.transportation.gov/Trucking-and-Motorcoaches/SMS-Input-Motor-Carrier-Census-Information/kjg3-diqy)

### 2.2 MCMIS Snapshot (Data Dissemination Program)
The **complete** motor carrier census + crash + inspection snapshot, more comprehensive than the piecemeal portal files. Historically distributed as a monthly snapshot via subscription (nominal fee) or FOIA; this is what serious data vendors build on.
- **Access:** subscription/FOIA; being reworked under MOTUS. **Action item: confirm current 2026 access path and price.**
- **Cadence:** monthly.
- **Trust:** 🟢 for events, 🔴 for self-reported census fields (same MCS-150 caveat).
- **Use:** this is likely our **system-of-record source** for the full historical event corpus. The portal files (§2.1) are the convenient front door; the MCMIS snapshot is the vault.
- **Link:** [Data Dissemination Program](https://www.fmcsa.dot.gov/registration/fmcsa-data-dissemination-program)

### 2.3 QCMobile API — `mobile.fmcsa.dot.gov`
Per-carrier lookup API returning the "Company Snapshot": identity, size, authority, insurance, safety rating, OOS summary, crash summary. JSON.
- **Access:** free; requires a **WebKey** tied to a Login.gov developer account.
- **Cadence:** reflects current MCMIS state; good for **on-demand freshness / enrichment**, not bulk backfill (rate-limited).
- **Role:** real-time "refresh this carrier" and validation cross-check against our batch data — **not** the primary ingestion path.
- **Links:** [QCMobile API docs](https://mobile.fmcsa.dot.gov/QCDevsite/docs/qcApi) · [API access](https://mobile.fmcsa.dot.gov/QCDevsite/docs/apiAccess)

### 2.4 SAFER Company Snapshot / A&I Online (`ai.fmcsa.dot.gov`)
The human-facing SMS/SAFER site. Shows public **absolute measures**, inspections, crashes, safety rating.
- **Reminder (from prior analysis):** for **property carriers**, percentile rankings + Crash Indicator + Hazmat BASICs are **hidden** (FAST Act). We rely on the *downloadable measures*, not on scraping percentiles that aren't there. Passenger-carrier percentiles are public.
- **Role:** reference for UX parity and spot-verification, not a data feed. Scraping is a fragile last resort; prefer the portal + API.
- **Links:** [SMS](https://ai.fmcsa.dot.gov/SMS/) · [Company Snapshot](https://safer.fmcsa.dot.gov/CompanySnapshot.aspx)

### 2.5 Licensing & Insurance (L&I)
Insurance filings (BIPD/cargo), authority grants/revocations, active/inactive status, pending/revoked authority.
- **Role:** powers **authority status** and **insurance status** — two of the highest-trust, highest-value fields for the "will this carrier's problems become the reader's problems" framing (a carrier losing authority or insurance is an immediate red flag).
- **Access:** L&I data is available via FMCSA; confirm bulk vs. per-record path under MOTUS. **Action item.**
- **Trust:** 🟢 (regulatory events, authoritative).

---

## 3. Secondary / enrichment sources (Tier 2 — add after MVP)

| Source | What it adds | Access | Trust | Notes |
|---|---|---|---|---|
| **NHTSA** (FARS, crash APIs) | Richer fatal-crash context, VIN decoding | Free API/bulk | 🟢 | Cross-reference, not carrier-keyed; join is nontrivial |
| **NTSB** | Deep investigation reports on major incidents | Free | 🟢 | Sparse; narrative color for notable carriers |
| **Federal Register** | Rulemakings, enforcement notices, revocations | Free API | 🟢 | Powers "regulatory context" + alerts |
| **BLS** | Industry wages, employment trends (occupation-level) | Free API | 🟢 | *Industry-level only* — never per-carrier pay |
| **Census / County Business Patterns** | Geographic/economic context | Free API | 🟢 | Map layers, regional benchmarking |
| **State DOT agencies** | State inspection/enforcement nuance | Varies wildly | 🟡 | Fragmented; low ROI early |

**Blunt take:** Tier 2 is where scope creep lives. None of it is needed to ship a great profile page. Resist until the core is trusted.

---

## 4. What the data CANNOT tell us (say this out loud, repeatedly)

The brief's most emotionally compelling promises have **no public data behind them**. We must not imply otherwise.

| Promised feature | Reality |
|---|---|
| "Should a driver work here?" (pay, home time, culture) | ❌ Not in any federal dataset. Requires UGC/reviews (Phase 2+, heavy moderation/defamation risk). |
| Driver **turnover** per carrier | ❌ Not published per carrier, anywhere. |
| Accurate **fleet size / driver count** | 🔴 Self-reported MCS-150; often years stale. Use inspection *volume* as a better activity proxy. |
| **Growth prediction** | ⚠️ Forecasting on 🔴 data = confident noise. Frame as "activity trend from inspection volume," not "growth." |
| Equipment age / reliability | ❌ Not per-carrier public. Inspection *maintenance violations* are the closest legitimate signal. |

**This table is a feature, not an apology.** Being the platform that clearly states the limits of its own data is the trust differentiator. SAFER never does this.

---

## 5. Known data-quality landmines

1. **Self-reported census (MCS-150).** Power units, drivers, mileage — stale and gameable. → low-confidence badges + "last updated" dates everywhere; derive activity from events.
2. **Crash fault / preventability.** Historically *all* reportable crashes counted regardless of fault — a well-known fairness criticism. FMCSA's Crash Preventability Determination Program reclassifies some. → we must surface preventability where known and never present raw crash counts as "the carrier's fault."
3. **Small-carrier statistical insignificance.** A carrier with 3 inspections can look catastrophic or perfect on noise alone. → any derived score needs **minimum-data thresholds** and honest "insufficient data" states. This is also legal cover.
4. **Entity resolution.** Reincarnated carriers (a bad carrier reopens under a new USDOT#), DBA vs legal names, chameleon carriers. → entity resolution is a real engineering problem, not a nice-to-have; the census USDOT# is the join key but is not sufficient alone.
5. **Reporting lag & state variation.** Crash/inspection reporting completeness varies by state and lags by weeks/months. → "data through <date>" disclaimers; never imply real-time.

---

## 6. Recommended ingestion priority (drives the schema work)

1. **Company Census** (identity + metadata) → the spine every profile hangs on.
2. **Inspections + violations** (event, 🟢) → the richest trustworthy signal; powers most of the honest dashboard.
3. **Crashes** (event, 🟢/🟡) → with preventability handling.
4. **Authority + Insurance (L&I)** (🟢) → highest-value binary red flags.
5. **Safety Ratings** → note: only a minority of carriers are ever rated (a compliance review is required); most are "Not Rated." Design the UI for the *absence* of a rating as the default, not the exception.

Everything in Tier 2 waits.

---

## 7. Open action items (to confirm during build)

- [ ] Confirm 2026 MCMIS snapshot access path + cost under MOTUS.
- [ ] Confirm L&I bulk access mechanism (bulk file vs per-record).
- [ ] Pull one real Company Census + one Inspection file; document actual columns/types (schema truth, not docs).
- [ ] Get a QCMobile WebKey (Login.gov) and record rate limits.
- [ ] Map old (950+) → new (~116) violation groups; store the crosswalk as versioned reference data.
- [ ] Verify Socrata SODA rate limits + whether an app token is warranted.

---

## Sources
- [FMCSA Open Data / Data Dissemination Program](https://www.fmcsa.dot.gov/registration/fmcsa-data-dissemination-program)
- [FMCSA Online Safety Data Resources](https://www.fmcsa.dot.gov/safety/research-and-analysis/online-safety-data-resources)
- [Company Census File (data.transportation.gov)](https://data.transportation.gov/Trucking-and-Motorcoaches/Company-Census-File/az4n-8mr2)
- [Motor Carrier Registrations — Census Files](https://data.transportation.gov/Trucking-and-Motorcoaches/Motor-Carrier-Registrations-Census-Files/4a2k-zf79)
- [SMS Input — Motor Carrier Census Information](https://data.transportation.gov/Trucking-and-Motorcoaches/SMS-Input-Motor-Carrier-Census-Information/kjg3-diqy)
- [QCMobile API docs](https://mobile.fmcsa.dot.gov/QCDevsite/docs/qcApi) · [API access](https://mobile.fmcsa.dot.gov/QCDevsite/docs/apiAccess)
- [SMS (A&I online)](https://ai.fmcsa.dot.gov/SMS/) · [SAFER Company Snapshot](https://safer.fmcsa.dot.gov/CompanySnapshot.aspx)
- [SMS Methodology PDF](https://csa.fmcsa.dot.gov/documents/smsmethodology.pdf)
- [Safety Fitness Determination (FMCSA)](https://www.fmcsa.dot.gov/regulations/safety-fitness-determinations)
