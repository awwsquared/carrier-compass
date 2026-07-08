# Carrier Directory / Index Page

> **Status:** Built + rendered, 2026-07-07. Turns the orphan profile pages into a navigable mini-site.

---

## 1. What it is
`web/generate_index.py` renders a single **searchable, sortable directory** of every carrier in
`mart_carrier_profile` (400 real carriers; the 5 synthetic SCD-2 test carriers are filtered out).
Each row links to that carrier's static profile page (`carrier-<usdot>.html`).

`web/generate_profile.py all` now regenerates all 400 profile pages so every directory link resolves.

## 2. Features
- **Client-side search** (name / USDOT / state) — instant filter, no server.
- **Click-to-sort** any column (numeric-aware).
- Default sort = crash count desc, so the megafleets surface first (Schneider, Prime, Old Dominion, US Xpress).
- Honesty carried through: vehicle-OOS shown only for carriers with 5+ inspections; footer notes crash
  counts aren't fleet-size-adjusted; educational disclaimer.
- Self-contained static HTML (inline CSS + a few lines of vanilla JS) — the SEO/ISR pattern at directory scale.

## 3. Why this was the right sample-scale move
With the population load deferred, the highest-value step was **navigability**: individual profile pages
were unreachable without knowing a USDOT. The directory makes the whole thing a browsable product and
demonstrates the directory/SEO strategy in miniature — all achievable with the 400-carrier sample.

## 4. Honest limits
- **Top-of-directory = biggest fleets**, because it sorts by raw crash count (not exposure-normalized).
  This visibly re-surfaces the flagged need for per-power-unit normalization before any ranking is fair.
- Links work when opened locally (`web/output/index.html`); a hosted single-page render can't navigate
  to sibling files.
- 400 carriers, not the ~600k active population (sample scale, by choice).

## 5. Site so far (`web/output/`)
`index.html` (directory) → `carrier-<usdot>.html` × 400 (profiles). A real, if small, static site built
entirely from the tested gold marts.

**Next candidates:** exposure-normalized crash/violation rates (so the directory can rank *fairly*);
glossary/education layer; carrier A/B comparison; then QCMobile insurance + Next.js port.
