# Flagship Carrier Profile — Design Spec

> **Status:** Living document. First draft, 2026-07-07.
> **Purpose:** Define the carrier profile page — the product's core surface and SEO/portfolio
> centerpiece. Every element here maps to a data source and a trust level, which makes this doc
> the direct input to the database schema (`03-schema.md`, next).
> **Companion:** rendered wireframe (Swift worked example) produced in session.

---

## 0. Project posture (read first)

This is an **educational / portfolio project** grounded in real public data, built for the craft
and for genuine honesty about a real industry. It is **not** a commercial service and must **not**
present itself as authoritative advice. Everything below is shaped by that.

---

## 1. Legal-safety design principles (non-negotiable)

The one real risk is **defamation** — publishing something evaluative about a *named real carrier*
that is wrong or reads as an accusation. These principles reduce that to near-zero. They constrain
copy and UI, so they live here, not in a footnote.

1. **Facts + citation + trend — never verdicts or advice.**
   Every statement about a carrier must be a *verifiable fact traceable to a public source*, ideally
   with its trend. The reader draws conclusions; we never do it for them about a named company.
   - ✅ "Vehicle-maintenance violations per inspection rose from 3.1 to 4.2 over 24 months (FMCSA
     roadside inspections, through May 2026)."
   - ❌ "The truck you'll be assigned is more likely to have problems." (evaluative advice)
   - **This revises the "Carrier Compass read"** from the wireframe: keep the plain-language,
     serif-voiced summary, but every sentence is descriptive + sourced. Interpretive phrasing is only
     allowed when it is an obvious restatement of displayed data and is non-defamatory.

2. **Public-domain data via official channels only.** FMCSA/DOT bulk downloads + QCMobile API.
   **Do not scrape SAFER** (terms-of-service). See `01-data-source-inventory.md`.

3. **Persistent educational disclaimer** on every page (footer + profile header microcopy):
   *"Educational project. Not affiliated with FMCSA or any carrier. Data from public FMCSA records
   through [date]. For official records, see SAFER."*

4. **No third-party logos or trademarks.** Factual legal-name references only (nominative fair use).
   No carrier logos, no "official" framing.

5. **Derived scores are allowed** as *our own* transparent, open-methodology, clearly-educational
   metrics — with minimum-data thresholds and honest "insufficient data" states. Descriptive framing,
   never defamatory. (Full scoring methodology is its own doc, later.)

6. **Never publish FMCSA-hidden data.** Property-carrier percentiles, Crash Indicator, Hazmat BASICs
   are withheld by FMCSA (FAST Act). We show the *fact of* their withholding, not reconstructed values.

---

## 2. Page anatomy (top → bottom = inverted pyramid)

Verdict-shaped *facts* first, raw detail below. Order is deliberate.

| # | Section | Job | Primary data |
|---|---|---|---|
| 1 | Educational banner | Set context immediately | static |
| 2 | Identity header | Who this is + corporate parent + freshness | census, L&I |
| 3 | Status pills | Authority / insurance / safety rating at a glance | L&I, ratings |
| 4 | "The Carrier Compass read" | Plain-language, **sourced** summary of the facts | derived from all |
| 5 | Key facts (metric cards) | Size + activity + crashes, each trust-badged | census, inspections, crashes |
| 6 | Safety & compliance | Category measures + 24-mo trend (no ranking) | inspections/violations, SMS |
| 7 | Out-of-service vs national avg | Safe aggregate comparison | inspections + national aggregates |
| 8 | Crashes (24 mo) | Counts by severity + preventability + "fault not implied" | crashes |
| 9 | How to read this | Inline education (core feature) | static/reference |
| 10 | Sources + report a correction | Attribution + dispute seed | metadata |

---

## 3. Section detail + data mapping (feeds the schema)

### 2. Identity header
- Legal name, DBA name, USDOT#, MC/MX/FF#, physical + mailing address, entity/operation type.
- **Corporate parent** ("part of Knight-Swift") — flags the entity-resolution problem; may be manual
  reference data at first (FMCSA data doesn't cleanly model corporate families).
- **Freshness split is mandatory:** census "as of" date vs event data "through" date shown separately.
- Fields → `carrier` (census) + `authority`/`insurance` (L&I).

### 3. Status pills
- Authority status (active/inactive/revoked/pending), insurance on file (Y/N + BIPD amount),
  safety rating (Satisfactory / Conditional / Unsatisfactory / **Not rated**).
- **"Not rated" is the DEFAULT**, not the exception — most carriers were never subject to a compliance
  review. UI must treat absence of a rating as normal, not as an error or a blank.
- Fields → `authority`, `insurance`, `safety_rating`.

### 4. The Carrier Compass read
- Serif (`--font-voice`) plain-language summary. **Per §1.1: descriptive + sourced only.**
- Generation options (decide in scoring/AI doc): (a) deterministic template filled from computed
  facts — safest, fully controllable; (b) LLM constrained to displayed facts with citations. Lean (a)
  for launch; (b) is a later, guard-railed enhancement.
- Always includes the "does not measure pay/home-time/turnover — no public data exists" caveat.

### 5. Key facts (metric cards)
Each card = value + **trust badge** (🟢 verified event / 🟡 caution / 🔴 self-reported) + as-of date.
- Power units, drivers → 🔴 self-reported (MCS-150). Never presented as authoritative.
- Inspections (24 mo) → 🟢 our best *activity* proxy.
- Crashes (24 mo) → 🟡 "fault not implied."
- Fields → `carrier`, aggregates over `inspection`, `crash`.

### 6. Safety & compliance
- Per category: raw **measure**, **direction** (improving/stable/worsening over 24 mo), **sparkline**.
- **No national percentile, no ALERT, no peer ranking** (FAST Act + defamation avoidance).
- Categories shown: Unsafe Driving, HOS Compliance, Vehicle Maintenance, Driver Fitness,
  Controlled Substances. Crash Indicator + Hazmat shown as **explicitly withheld** with reason.
- **2026 SMS overhaul:** violation taxonomy is versioned (950+ codes → ~116 groups). Trends spanning
  the change must use the crosswalk or be segmented — never silently mix code systems.
- **Insufficient-data guard:** categories/carriers below a minimum inspection count render an honest
  "not enough data to show a trend" state, not a misleading number.
- Fields → `violation` (coded, versioned), `inspection`, SMS-derived measures.

### 7. Out-of-service vs national average
- Vehicle OOS% and Driver OOS% for the carrier, with a **national-average reference marker**.
- Legally safe: a national aggregate is not a peer ranking of named carriers. Also a good teaching moment.
- Fields → derived from `inspection` (carrier) + periodic `national_aggregate` reference table.

### 8. Crashes (24 mo)
- Counts by severity: fatal / injury / tow-away. **Preventable** shown only where FMCSA determined it.
- Persistent microcopy: **"A crash here does not mean the carrier was at fault."**
- Fields → `crash` (date, state, severity, preventability_status, fatalities, injuries).

### 9. How to read this
- Inline glossary/explainers (measure, OOS, BASIC, authority, etc.). **Core feature**, not decoration —
  the project is educational. Likely a reusable `<Explainer term="...">` component + a `glossary` table.

### 10. Sources + report a correction
- Per-source attribution with as-of dates + methodology link.
- "Report a correction" seeds a future dispute/feedback path (also good-faith defamation mitigation).

---

## 4. Required non-happy-path states (design these, don't bolt on)

1. **Insufficient data** — small carriers; suppress trends/scores, explain why.
2. **Not rated** — the default safety-rating state.
3. **Inactive / revoked authority** — prominent, factual, non-editorial banner.
4. **Stale census** — old MCS-150; loud "as of" dating.
5. **Reincarnated / chameleon carrier** — later; flag possible successor relationships factually.

---

## 5. Explicitly out of scope for MVP profile (anti-scope-creep)
Maps/GIS · radar charts · carrier-vs-carrier comparison · forecasting/ML · reviews/UGC ·
monetization surfaces. Revisit post-MVP, in priority order TBD.

---

## 6. → Field inventory for the schema (next doc)
Entities implied above, to model in `03-schema.md`:
`carrier` · `authority` · `insurance` · `safety_rating` · `inspection` · `violation` (versioned codes) ·
`crash` · `national_aggregate` (reference) · `glossary` (reference) · `violation_code_crosswalk` (reference) ·
`source_snapshot` (provenance/freshness) · `correction_report`.
Provenance + as-of dating is a first-class concern on every fact-bearing table.
