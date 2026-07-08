"""
Carrier Compass — static carrier-profile generator.

Renders ONE carrier's profile page to self-contained, indexable HTML from the real gold marts
(mart_carrier_profile + carrier_monthly_metric) and the crash table. This is the SSG / ISR pattern
from the charter (every carrier = a fast, static, googleable page); Next.js is the production
framework but the query->render essence is identical.

Enforces the profile spec's legal guardrails: facts + citation + trend (no verdicts), educational
disclaimer, trust badges, "not rated" default, "fault not implied", dual freshness dates, and the
data_sufficient honesty guard.

Run: python web/generate_profile.py 54283 264184
Output: web/output/carrier-<usdot>.html
"""

import html
import os
import sys
from datetime import date

import psycopg

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "web", "output")
DSN = os.environ.get(  # local dev default; override via CC_DSN / .env
    "CC_DSN", "host=127.0.0.1 port=5433 dbname=carrier_compass user=cc password=carrier_compass_dev")

RATING = {"S": "Satisfactory", "C": "Conditional", "U": "Unsatisfactory"}

def esc(v):
    return html.escape("" if v is None else str(v))

def badge(kind):
    # trust dot: green verified event / amber caution / red self-reported
    color = {"green": "#1d9e75", "amber": "#ba7517", "red": "#c0392b"}[kind]
    label = {"green": "verified event data", "amber": "fault not implied",
             "red": "self-reported"}[kind]
    return (f'<span class="trust"><span class="dot" style="background:{color}"></span>{label}</span>')

def fmt(n):
    return "—" if n is None else f"{n:,}"


def sparkline(points, w=320, h=48):
    """points: list of (label, value). Returns inline SVG polyline or an honest empty state."""
    vals = [v for _, v in points if v is not None]
    if len(vals) < 2:
        return '<div class="muted small">Not enough data to show a trend.</div>'
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    n = len(points)
    pts = []
    for i, (_, v) in enumerate(points):
        if v is None:
            continue
        x = round(i * (w - 8) / (n - 1) + 4, 1)
        y = round(h - 6 - (v - lo) / rng * (h - 12), 1)
        pts.append(f"{x},{y}")
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" preserveAspectRatio="none" '
            f'role="img" aria-label="trend">'
            f'<polyline points="{" ".join(pts)}" fill="none" stroke="#185fa5" stroke-width="2"/></svg>')


def fetch(cur, usdot):
    cur.execute("select * from analytics_marts.mart_carrier_profile where usdot=%s", (usdot,))
    cols = [d.name for d in cur.description]
    row = cur.fetchone()
    if not row:
        return None
    p = dict(zip(cols, row))
    cur.execute("""select to_char(month,'YYYY-MM'), veh_oos_rate, inspection_count
                   from analytics_marts.mart_carrier_monthly_metric
                   where usdot=%s order by month""", (usdot,))
    p["monthly"] = cur.fetchall()
    cur.execute("""select crash_date, report_state, severity, preventability
                   from crash where usdot=%s order by crash_date desc limit 8""", (usdot,))
    p["recent_crashes"] = cur.fetchall()
    return p


def carrier_read(p):
    """Deterministic, descriptive + sourced summary. No verdicts (legal guardrail)."""
    name = p["legal_name"].title() if p["legal_name"] else f"USDOT {p['usdot']}"
    through = p["events_through"] or "the latest available date"
    census = p["census_as_of"] or "an unknown date"
    return (
        f"Based on public FMCSA records (inspections and crashes through {through}), "
        f"{esc(name)} has <strong>{fmt(p['insp_count'])}</strong> roadside inspections and "
        f"<strong>{fmt(p['crash_count'])}</strong> reported crashes in this dataset. "
        f"{p['veh_oos_rate'] if p['veh_oos_rate'] is not None else '—'}% of its inspections found a "
        f"vehicle out-of-service condition and "
        f"{p['drv_oos_rate'] if p['drv_oos_rate'] is not None else '—'}% a driver out-of-service "
        f"condition. Of its crashes, <strong>{fmt(p['fatal_crashes'])}</strong> were fatal and "
        f"<strong>{fmt(p['injury_crashes'])}</strong> involved injuries; "
        f"<strong>{fmt(p['crashes_not_reviewed'])}</strong> have not been reviewed for preventability "
        f"— a crash in this record does not mean the carrier was at fault. "
        f"Fleet size and driver counts below are self-reported (MCS-150, last updated {census}) and "
        f"may be out of date. These figures describe safety and compliance only; no public dataset "
        f"reports pay, home time, or driver turnover."
    )


def render(p):
    name = p["legal_name"].title() if p["legal_name"] else f"USDOT {p['usdot']}"
    rating = RATING.get(p["safety_rating"], "Not rated")
    rating_cls = "ok" if p["safety_rating"] == "S" else ("warn" if p["safety_rating"] in ("C", "U") else "neutral")
    auth = p.get("authority_status") or "none"
    auth_label = {"active": "Authority: Active", "inactive": "Authority: Inactive",
                  "none": "Authority: None on file"}.get(auth, f"Authority: {auth}")
    auth_cls = "ok" if auth == "active" else ("warn" if auth == "inactive" else "neutral")
    trend = sparkline([(m, r) for m, r, _ in p["monthly"]])
    suff_note = "" if p["data_sufficient"] else (
        '<div class="muted small">Based on fewer than 5 inspections — treat as low confidence.</div>')

    crash_rows = "".join(
        f"<tr><td>{esc(d)}</td><td>{esc(st)}</td><td>{esc(sev)}</td>"
        f"<td>{'not preventable' if pv=='not_preventable' else 'not reviewed'}</td></tr>"
        for d, st, sev, pv in p["recent_crashes"]) or \
        '<tr><td colspan="4" class="muted">No crashes in this dataset.</td></tr>'

    def stat(label, value, trust):
        return (f'<div class="card"><div class="lbl">{label}</div>'
                f'<div class="val">{value}</div>{badge(trust)}</div>')

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(name)} (USDOT {p['usdot']}) — Carrier Compass</title>
<meta name="description" content="Public FMCSA safety and compliance record for {esc(name)}, USDOT {p['usdot']}: inspections, out-of-service rates, and crashes. Educational project.">
<style>
:root{{--fg:#1a1a18;--mut:#6b6b66;--line:#e6e4dd;--bg:#faf9f5;--card:#fff;--accent:#185fa5;--banner-bg:#fbeee0;--banner-fg:#7a4a12;--ok-bg:#e1f5ee;--ok-fg:#0f6e56;--warn-bg:#faeeda;--warn-fg:#854f0b;--neu-bg:#f1efe8;--neu-fg:#5f5e5a;--fatal:#a32d2d}}
:root[data-theme="dark"]{{--fg:#e8e6e0;--mut:#a09d95;--line:#34332f;--bg:#191816;--card:#232220;--accent:#7fb2e8;--banner-bg:#33291a;--banner-fg:#e0b878;--ok-bg:#123a2e;--ok-fg:#7fd8b5;--warn-bg:#3a2e18;--warn-fg:#e6b774;--neu-bg:#2c2b28;--neu-fg:#c3c1b9;--fatal:#e88a8a}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--fg:#e8e6e0;--mut:#a09d95;--line:#34332f;--bg:#191816;--card:#232220;--accent:#7fb2e8;--banner-bg:#33291a;--banner-fg:#e0b878;--ok-bg:#123a2e;--ok-fg:#7fd8b5;--warn-bg:#3a2e18;--warn-fg:#e6b774;--neu-bg:#2c2b28;--neu-fg:#c3c1b9;--fatal:#e88a8a}}}}
*{{box-sizing:border-box}} body{{margin:0;font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg)}}
.wrap{{max-width:860px;margin:0 auto;padding:24px}}
.theme-toggle{{position:fixed;top:14px;right:14px;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:13px;cursor:pointer;z-index:10}}
.banner{{background:var(--banner-bg);color:var(--banner-fg);border-radius:8px;padding:8px 14px;font-size:13px;margin-bottom:20px}}
h1{{font-size:26px;margin:0 0 4px}} h2{{font-size:18px;margin:32px 0 12px;font-weight:600}}
.sub{{color:var(--mut);font-size:14px}}
.pills{{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}}
.pill{{font-size:13px;padding:4px 12px;border-radius:999px}}
.pill.ok{{background:var(--ok-bg);color:var(--ok-fg)}} .pill.warn{{background:var(--warn-bg);color:var(--warn-fg)}}
.pill.neutral{{background:var(--neu-bg);color:var(--neu-fg)}}
.read{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;font-size:16px}}
.read .tag{{font-size:13px;font-weight:600;color:var(--accent);margin-bottom:8px}}
.read .caveat{{color:var(--mut);font-size:13px;margin-top:10px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}}
.lbl{{color:var(--mut);font-size:13px}} .val{{font-size:24px;font-weight:600;margin:2px 0 6px}}
.trust{{display:inline-flex;align-items:center;gap:6px;font-size:11px;color:var(--mut)}}
.dot{{width:8px;height:8px;border-radius:50%;display:inline-block}}
table{{width:100%;border-collapse:collapse;font-size:14px;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}}
th,td{{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line)}} th{{color:var(--mut);font-weight:500}}
.muted{{color:var(--mut)}} .small{{font-size:13px}}
.two{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}}
footer{{margin-top:32px;padding-top:14px;border-top:1px solid var(--line);color:var(--mut);font-size:13px}}
.note{{font-size:12px;color:var(--mut);margin-top:6px}}
</style></head>
<body>
<button class="theme-toggle" id="ttbtn" onclick="ttoggle()" aria-label="Toggle dark mode">🌙</button>
<script>
function applyT(t){{document.documentElement.setAttribute('data-theme',t);var b=document.getElementById('ttbtn');if(b)b.textContent=t==='dark'?'☀️':'🌙';}}
function ttoggle(){{var c=document.documentElement.getAttribute('data-theme')||(matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light');var n=c==='dark'?'light':'dark';localStorage.setItem('cc-theme',n);applyT(n);}}
(function(){{var s=localStorage.getItem('cc-theme');applyT(s?s:(matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light'));}})();
</script>
<div class="wrap">

<div class="banner">Educational project — not affiliated with FMCSA or any carrier. Data from public
FMCSA records. For official records see <a href="https://safer.fmcsa.dot.gov/">SAFER</a>.</div>

<h1>{esc(name)}</h1>
<div class="sub">USDOT {p['usdot']} &middot; {esc(p['mc_docket']) or 'no MC docket'} &middot; {esc(p['phy_state']) or '—'}
&middot; data through {esc(p['events_through']) or '—'} &middot; census as of {esc(p['census_as_of']) or '—'}</div>

<div class="pills">
  <span class="pill {auth_cls}">{auth_label}</span>
  <span class="pill {rating_cls}">Safety rating: {rating}</span>
  <span class="pill neutral">Insurance: not loaded (needs QCMobile API key)</span>
</div>

<div class="read">
  <div class="tag">The Carrier Compass read</div>
  <div>{carrier_read(p)}</div>
</div>

<h2>Key facts</h2>
<div class="grid">
  {stat("Power units", fmt(p['power_units']), "red")}
  {stat("Drivers", fmt(p['total_drivers']), "red")}
  {stat("Inspections", fmt(p['insp_count']), "green")}
  {stat("Crashes", fmt(p['crash_count']), "amber")}
</div>

<h2>Out-of-service rates</h2>
<div class="two">
  <div class="card"><div class="lbl">Vehicle out-of-service</div>
    <div class="val">{p['veh_oos_rate'] if p['veh_oos_rate'] is not None else '—'}%</div>
    <div class="note">Share of this carrier's inspections with a vehicle placed out of service.</div></div>
  <div class="card"><div class="lbl">Driver out-of-service</div>
    <div class="val">{p['drv_oos_rate'] if p['drv_oos_rate'] is not None else '—'}%</div>
    <div class="note">National-average comparison pending (reference data not yet loaded).</div></div>
</div>

<h2>Vehicle out-of-service trend</h2>
<div class="card">{trend}{suff_note}
  <div class="note">Monthly vehicle out-of-service rate from roadside inspections (FMCSA).</div></div>

<h2>Crashes</h2>
<div class="grid">
  {stat("Fatal", fmt(p['fatal_crashes']), "amber")}
  {stat("Injury", fmt(p['injury_crashes']), "amber")}
  {stat("Tow-away", fmt(p['tow_crashes']), "amber")}
  {stat("Not reviewed", fmt(p['crashes_not_reviewed']), "amber")}
</div>
<div class="two" style="margin-top:12px;">
  <div class="card"><div class="lbl">Crashes per 100 power units</div>
    <div class="val">{p['crashes_per_100_pu'] if (p.get('crashes_per_100_pu') is not None and p.get('exposure_sufficient')) else '—'}</div>
    <div class="note">Fleet-size-adjusted rate ({fmt(p['power_units'])} power units). Denominator is
    self-reported, so treat as directional. {'' if p.get('exposure_sufficient') else 'Fleet too small to normalize reliably.'}</div></div>
</div>
<div class="note">A crash appearing here does not mean the carrier was at fault. "Not reviewed" =
FMCSA has not made a preventability determination. Raw counts favor large fleets — see the rate above.</div>
<h3 style="font-size:15px;margin:16px 0 8px;font-weight:600">Most recent crashes</h3>
<table><thead><tr><th>Date</th><th>State</th><th>Severity</th><th>Preventability</th></tr></thead>
<tbody>{crash_rows}</tbody></table>

<h2>How to read this</h2>
<div class="read small">An <strong>out-of-service</strong> event means an inspector pulled the vehicle or
driver off the road on the spot. Numbers here are raw measures from public data, shown with their
trend — we do not publish a national percentile ranking (FMCSA withholds those for freight carriers).
Fleet size and driver counts are self-reported and may be stale.</div>

<footer>
Sources: FMCSA MCMIS census, roadside inspections, and SMS crash file (public domain).
Census as of {esc(p['census_as_of']) or '—'}; events through {esc(p['events_through']) or '—'}.
&middot; <a href="#">Methodology</a> &middot; <a href="#">Report a correction</a><br>
Generated by Carrier Compass — an educational project. Not official FMCSA data.
</footer>

</div></body></html>"""


def main():
    os.makedirs(OUT, exist_ok=True)
    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        if len(sys.argv) > 1 and sys.argv[1] == "all":
            cur.execute("select usdot from analytics_marts.mart_carrier_profile order by usdot")
            usdots = [r[0] for r in cur.fetchall()]
        else:
            usdots = [int(a) for a in sys.argv[1:]] or [54283]
        for u in usdots:
            p = fetch(cur, u)
            if not p:
                print(f"  usdot {u}: not found in mart"); continue
            path = os.path.join(OUT, f"carrier-{u}.html")
            with open(path, "w", encoding="utf-8") as f:
                f.write(render(p))
            print(f"  wrote {path}  ({p['legal_name']}, insp={p['insp_count']}, crashes={p['crash_count']})")


if __name__ == "__main__":
    main()
