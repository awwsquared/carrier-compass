# Exposure Normalization + Major Named Carriers

> **Status:** Built + verified, 2026-07-07. The project's clearest "derived insight over raw data" win.

---

## 1. Major carriers added

`pipeline/load_majors.py` (+ `pipeline/fetch/fetch_majors.py`) searched the census by name, picked the
largest fleet per name by power units, and loaded **32 major carriers** and their **7,218 crashes**
(crash table now 16,028 rows). Names now in the platform: UPS, FedEx (Ground + Freight), Amazon
Logistics, Walmart, XPO, Estes, Saia, Crete, CR England, Marten, Heartland, Roehl, Maverick, Covenant,
US Xpress, Knight, Sysco, and more.

**Entity-resolution finding (honest):** some requested names came back tiny or missing because their
trucking is outsourced or filed under a holding company — the well-known **TMC** flatbed carrier
operates as *Annett Holdings*, **Dollar General** and **Target** run mostly dedicated/outsourced fleets
(few self-reported power units). Name search alone can't resolve corporate structure; a real
entity-resolution layer (parent/DBA graph) is future work.

## 2. Exposure normalization — the headline

Added to `mart_carrier_profile`:
- `crashes_per_100_pu` = crashes ÷ power units × 100 (null when power units unknown/0).
- `exposure_sufficient` = power units ≥ 25 (suppresses tiny-fleet noise).

**Why it matters — the ranking inverts:**

| Carrier | Power units | Crashes | Crashes/100 PU |
|---|---:|---:|---:|
| UPS | 112,321 | 2,263 | **2.01** |
| Amazon Logistics | 15,259 | 347 | **2.27** |
| Werner | 9,888 | 278 | **2.81** |
| FedEx Freight | 17,633 | 615 | **3.49** |
| Old Dominion | 10,999 | 458 | **4.16** |
| … | | | |
| Covenant | 816 | 159 | **19.49** |

By **raw** crashes, UPS looks like the most dangerous carrier in America. **Per 100 power units**, it's
one of the *safest* — it just has the most trucks. The megafleets that dominate raw counts drop to the
bottom; mid-size carriers surface. This is exactly the insight raw FMCSA data hides, and it's now
shown on every profile page and sortable in the directory.

## 3. Honesty (kept front-and-center)
- **Self-reported denominator:** power units come from the MCS-150 (🔴 low-trust), so the rate is
  *directional, not exact* — stated on the page and directory footer.
- **Small-fleet variance:** normalizing by a small denominator is noisy (e.g. a 200-truck fleet with 87
  crashes = 43.5/100PU). The `exposure_sufficient` guard (≥25 PU) trims the worst of it, and the rate is
  always shown **alongside** raw counts + fleet size so readers see the whole picture.
- **Still not fault:** the rate measures crash *involvement* per truck, not blame.
- Ideal exposure denominator is vehicle-miles-traveled (VMT), not power units; VMT isn't reliably public
  per carrier, so power units is the standard available proxy (FMCSA's own crash indicator uses it too).

## 4. Where shown
- **Profile page:** a "Crashes per 100 power units" card in the crash section, with the fleet-size caveat.
- **Directory:** a sortable "Crashes/100 PU" column — click it to rank the whole set fairly.
- `mart_carrier_profile` now 437 carriers (432 real in the directory).

## 5. Next candidates
Exposure-normalize **violations** too (per inspection) · a transparent composite educational score
(now that we have a fair base metric) · entity-resolution/parent-company graph · glossary · Next.js port.
