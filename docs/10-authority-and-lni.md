# Authority Status + the L&I Data Reality

> **Status:** 2026-07-07. Fills the profile page's authority pill with real data, and documents the
> honest limit on insurance data.

---

## 1. What we found about FMCSA Licensing & Insurance (L&I) data

- The Socrata "Licensing and Insurance" datasets (`jeyh-5nsj`, `pr3m-hsey`, `n46a-mfgy`, `7xzn-4j4j`)
  are **non-tabular** — the resource API returns `403 "no row or column access to non-tabular tables"`.
  They're external/federated links, not queryable feeds. So there is **no bulk public insurance feed
  on the DOT portal**.
- Full insurance data (BIPD on file, insurer, policy dates, revocations) flows through the **QCMobile
  API**, which requires a **Login.gov WebKey** — per-carrier, rate-limited, not scriptable without the key.
- **Authority status, however, is already in the census we load** — each MC docket carries a
  `docket{1,2,3}_status_code` (A = active, I = inactive). No new access needed.

## 2. What we shipped: real authority status

Derived operating-authority status from census docket codes (`pipeline/scd2_carrier_poc.py :: authority_status`):
`active` if any docket is active, `inactive` if dockets exist but none active, else `none`.

Flowed through `carrier.authority_status` → `stg_carrier` → `mart_carrier_profile` → the profile page's
**Authority pill** (green Active / amber Inactive / neutral None on file).

Distribution across the mart's 405 carriers: **337 active · 5 inactive · 63 none on file.**
Swift (54283) and Schneider (264184) both correctly show **Authority: Active**.

## 3. What we did NOT fake: insurance

The page's insurance pill honestly reads **"Insurance: not loaded (needs QCMobile API key)."** We don't
invent an insurance status we can't source. Getting it requires one of:
- a **QCMobile WebKey** (free, Login.gov) → per-carrier authority + insurance via API, or
- the **L&I bulk file** via FMCSA's data-dissemination program (registration).

Either is a clean follow-up; both are gated on the user obtaining access.

## 4. A schema-migration lesson (recorded)

Adding `authority_status` to `db/schema.sql` did **not** alter the existing table — `create table if not
exists` only creates, never adds columns. The loader now runs an idempotent
`alter table carrier add column if not exists authority_status text`. **Takeaway:** schema evolution
needs real migrations (a `db/migrations/` folder or a tool like Alembic/sqitch), not edits to the
create script. Worth adding before the schema grows further.

## 5. Status
Profile page now shows: identity · **authority (real)** · safety rating · self-reported size (🔴) ·
inspections (🟢) · OOS rates + sufficiency guard · full crash record (🟡, fault-not-implied). Insurance
is the one honestly-labeled gap.

**Next:** national-average reference (OOS comparison markers) · exposure-normalized metrics · glossary ·
then QCMobile WebKey for insurance, and Next.js port.
