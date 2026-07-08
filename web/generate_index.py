"""
Carrier Compass — directory / index page generator.

Renders a single searchable, sortable directory of every carrier in mart_carrier_profile, each row
linking to its static profile page. Turns the orphan profile pages into a navigable mini-site and
demonstrates the SEO/directory strategy at sample scale.

Run: python web/generate_index.py   (then: python web/generate_profile.py all)
Output: web/output/index.html
"""

import html
import os

import psycopg

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "web", "output")
DSN = os.environ.get(  # local dev default; override via CC_DSN / .env
    "CC_DSN", "host=127.0.0.1 port=5433 dbname=carrier_compass user=cc password=carrier_compass_dev")
RATING = {"S": "Satisfactory", "C": "Conditional", "U": "Unsatisfactory"}

def esc(v):
    return html.escape("" if v is None else str(v))


def rows_html(rows):
    out = []
    for (usdot, name, state, auth, rating, insp, crash, fatal, veh_oos, suff,
         per100, exp_ok, pu) in rows:
        nm = (name or f"USDOT {usdot}").title()
        auth = auth or "none"
        auth_cls = {"active": "ok", "inactive": "warn"}.get(auth, "neutral")
        rate = RATING.get(rating, "Not rated")
        veh = "—" if veh_oos is None or not suff else f"{veh_oos}%"
        rt = f"{per100}" if (per100 is not None and exp_ok) else "—"
        out.append(
            f'<tr>'
            f'<td data-sort="{esc(nm)}"><a href="carrier-{usdot}.html">{esc(nm)}</a>'
            f'<div class="uden">USDOT {usdot} · {pu or 0:,} power units</div></td>'
            f'<td data-sort="{esc(state)}">{esc(state) or "—"}</td>'
            f'<td data-sort="{esc(auth)}"><span class="pill {auth_cls}">{esc(auth)}</span></td>'
            f'<td data-sort="{esc(rate)}">{esc(rate)}</td>'
            f'<td data-sort="{insp or 0}" class="num">{insp or 0}</td>'
            f'<td data-sort="{crash or 0}" class="num">{crash or 0}'
            + (f' <span class="fatal">({fatal} fatal)</span>' if fatal else "") + f'</td>'
            f'<td data-sort="{per100 if (per100 is not None and exp_ok) else -1}" class="num rate">{rt}</td>'
            f'<td data-sort="{veh_oos if (veh_oos is not None and suff) else -1}" class="num">{veh}</td>'
            f'</tr>')
    return "\n".join(out)


def main():
    os.makedirs(OUT, exist_ok=True)
    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("""select usdot, legal_name, phy_state, authority_status, safety_rating,
                              insp_count, crash_count, fatal_crashes, veh_oos_rate, data_sufficient,
                              crashes_per_100_pu, exposure_sufficient, power_units
                       from analytics_marts.mart_carrier_profile
                       where legal_name not like 'NEW CARRIER%'   -- drop SCD-2 proof's synthetic carriers
                       order by crash_count desc nulls last, insp_count desc""")
        rows = cur.fetchall()

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Carrier Directory — Carrier Compass</title>
<meta name="description" content="Searchable directory of commercial motor carriers with public FMCSA safety records. Educational project.">
<style>
:root{{--fg:#1a1a18;--mut:#6b6b66;--line:#e6e4dd;--bg:#faf9f5;--card:#fff;--accent:#185fa5;--banner-bg:#fbeee0;--banner-fg:#7a4a12;--ok-bg:#e1f5ee;--ok-fg:#0f6e56;--warn-bg:#faeeda;--warn-fg:#854f0b;--neu-bg:#f1efe8;--neu-fg:#5f5e5a;--fatal:#a32d2d}}
:root[data-theme="dark"]{{--fg:#e8e6e0;--mut:#a09d95;--line:#34332f;--bg:#191816;--card:#232220;--accent:#7fb2e8;--banner-bg:#33291a;--banner-fg:#e0b878;--ok-bg:#123a2e;--ok-fg:#7fd8b5;--warn-bg:#3a2e18;--warn-fg:#e6b774;--neu-bg:#2c2b28;--neu-fg:#c3c1b9;--fatal:#e88a8a}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--fg:#e8e6e0;--mut:#a09d95;--line:#34332f;--bg:#191816;--card:#232220;--accent:#7fb2e8;--banner-bg:#33291a;--banner-fg:#e0b878;--ok-bg:#123a2e;--ok-fg:#7fd8b5;--warn-bg:#3a2e18;--warn-fg:#e6b774;--neu-bg:#2c2b28;--neu-fg:#c3c1b9;--fatal:#e88a8a}}}}
*{{box-sizing:border-box}} body{{margin:0;font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg)}}
.wrap{{max-width:960px;margin:0 auto;padding:24px}}
.theme-toggle{{position:fixed;top:14px;right:14px;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:999px;padding:6px 12px;font-size:13px;cursor:pointer;z-index:10}}
.banner{{background:var(--banner-bg);color:var(--banner-fg);border-radius:8px;padding:8px 14px;font-size:13px;margin-bottom:20px}}
h1{{font-size:26px;margin:0 0 4px}} .sub{{color:var(--mut);font-size:14px;margin-bottom:16px}}
input#q{{width:100%;padding:11px 14px;font-size:15px;border:1px solid var(--line);border-radius:10px;margin-bottom:6px;background:var(--card);color:var(--fg)}}
.count{{color:var(--mut);font-size:13px;margin-bottom:14px}}
table{{width:100%;border-collapse:collapse;font-size:14px;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}}
th,td{{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{color:var(--mut);font-weight:500;cursor:pointer;user-select:none;white-space:nowrap}}
th:hover{{color:var(--fg)}} td.num,th.num{{text-align:right}}
a{{color:var(--accent);text-decoration:none;font-weight:500}} a:hover{{text-decoration:underline}}
.uden{{color:var(--mut);font-size:12px;font-weight:400}}
.pill{{font-size:12px;padding:2px 9px;border-radius:999px}}
.pill.ok{{background:var(--ok-bg);color:var(--ok-fg)}} .pill.warn{{background:var(--warn-bg);color:var(--warn-fg)}} .pill.neutral{{background:var(--neu-bg);color:var(--neu-fg)}}
.fatal{{color:var(--fatal);font-size:12px}}
td.rate{{font-weight:500;color:var(--accent)}}
footer{{margin-top:24px;color:var(--mut);font-size:13px}}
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
FMCSA records. Official records at <a href="https://safer.fmcsa.dot.gov/">SAFER</a>.</div>

<h1>Carrier directory</h1>
<div class="sub">Public FMCSA safety records for commercial motor carriers — search by name, USDOT, or state.</div>
<input id="q" type="search" placeholder="Search carriers — e.g. Swift, 264184, WI" aria-label="Search carriers">
<div class="count" id="count">{len(rows)} carriers</div>

<table id="tbl"><thead><tr>
  <th data-c="0">Carrier</th><th data-c="1">State</th><th data-c="2">Authority</th>
  <th data-c="3">Safety rating</th><th data-c="4" class="num">Inspections</th>
  <th data-c="5" class="num">Crashes</th><th data-c="6" class="num">Crashes/100 PU</th>
  <th data-c="7" class="num">Vehicle OOS</th>
</tr></thead>
<tbody>
{rows_html(rows)}
</tbody></table>

<footer>Sources: FMCSA MCMIS census, roadside inspections, SMS crash file (public domain).
<strong>Crashes/100 PU</strong> = crashes per 100 power units — a fleet-size-adjusted rate so large and
small carriers compare fairly. Shown only for carriers with 25+ power units; the denominator is
self-reported, so treat it as directional. Vehicle-OOS shown only where a carrier has 5+ inspections.
A crash does not imply carrier fault. Educational project — not official FMCSA data.</footer>
</div>
<script>
const tbl=document.getElementById('tbl'),tb=tbl.tBodies[0],q=document.getElementById('q'),cnt=document.getElementById('count');
const rows=[...tb.rows];
q.addEventListener('input',()=>{{const t=q.value.toLowerCase();let n=0;
  rows.forEach(r=>{{const show=r.textContent.toLowerCase().includes(t);r.style.display=show?'':'none';if(show)n++;}});
  cnt.textContent=n+' carriers';}});
let asc={{}};
tbl.tHead.addEventListener('click',e=>{{const th=e.target.closest('th');if(!th)return;const c=+th.dataset.c;asc[c]=!asc[c];
  const vis=rows.filter(r=>r.style.display!=='none');
  vis.sort((a,b)=>{{let x=a.cells[c].dataset.sort,y=b.cells[c].dataset.sort;
    const nx=parseFloat(x),ny=parseFloat(y);
    if(!isNaN(nx)&&!isNaN(ny)){{x=nx;y=ny;}}
    return (x>y?1:x<y?-1:0)*(asc[c]?1:-1);}});
  vis.forEach(r=>tb.appendChild(r));}});
</script>
</body></html>"""
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(f"wrote {os.path.join(OUT, 'index.html')} with {len(rows)} carriers")


if __name__ == "__main__":
    main()
