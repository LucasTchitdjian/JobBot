"""
JobBot - Veille emploi et alternance

Installation: pip install python-jobspy flask
Lancement:    python jobbot.py
Dashboard:    http://localhost:5000
"""

import argparse
import sqlite3
import threading
import time
import webbrowser
from collections import Counter
from datetime import datetime

import pandas as pd
from flask import Flask, jsonify, render_template_string, request
from jobspy import scrape_jobs

CONFIG = {
    "jobspy_sites": ["indeed", "linkedin", "google"],

    "keywords": [
        "développeur web",
        "cybersécurité",
    ],

    "contract_type": None,

    "location": "Paris, France",

    "results_per_keyword": 25,

    "distance_km": 25,

    "hours_old": 720,

    "db_path": "jobbot.db",
}

_CONTRACT_MAP = {
    "alternance": "internship",
    "stage":      "internship",
    "cdi":        "fulltime",
    "cdd":        "contract",
    "freelance":  "contract",
}

def contract_to_jobspy(contract_type: str) -> str | None:
    if not contract_type:
        return None
    return _CONTRACT_MAP.get(contract_type.lower())

def init_db():
    conn = sqlite3.connect(CONFIG["db_path"])
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            title         TEXT NOT NULL,
            company       TEXT,
            location      TEXT,
            salary        TEXT,
            description   TEXT,
            url           TEXT UNIQUE,
            site          TEXT,
            posted        TEXT,
            keyword       TEXT,
            contract_type TEXT,
            scan_date     TEXT NOT NULL,
            status        TEXT NOT NULL DEFAULT 'new'
        )
    """)
    conn.commit()
    conn.close()

def insert_job(job: dict) -> bool:
    if not job.get("title") or not job.get("url"):
        return False
    conn = sqlite3.connect(CONFIG["db_path"])
    try:
        conn.execute("""
            INSERT OR IGNORE INTO jobs
              (title,company,location,salary,description,url,site,posted,keyword,contract_type,scan_date,status)
            VALUES
              (:title,:company,:location,:salary,:description,:url,:site,:posted,:keyword,:contract_type,:scan_date,'new')
        """, {**{"contract_type": None}, **job, "scan_date": datetime.now().strftime("%d/%m/%Y %H:%M")})
        new = conn.total_changes > 0
        conn.commit()
        return new
    finally:
        conn.close()

def get_jobs(status_filter="all"):
    conn = sqlite3.connect(CONFIG["db_path"])
    conn.row_factory = sqlite3.Row
    q = "SELECT * FROM jobs ORDER BY id DESC" if status_filter == "all" else \
        "SELECT * FROM jobs WHERE status=? ORDER BY id DESC"
    rows = conn.execute(q, () if status_filter == "all" else (status_filter,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def update_status(job_id: int, status: str):
    conn = sqlite3.connect(CONFIG["db_path"])
    conn.execute("UPDATE jobs SET status=? WHERE id=?", (status, job_id))
    conn.commit()
    conn.close()

def get_stats():
    conn = sqlite3.connect(CONFIG["db_path"])
    conn.row_factory = sqlite3.Row
    row = conn.execute("""
        SELECT COUNT(*) AS total,
               SUM(status='new') AS new, SUM(status='interested') AS interested,
               SUM(status='applied') AS applied, SUM(status='rejected') AS rejected
        FROM jobs
    """).fetchone()
    conn.close()
    return dict(row)

SITE_LABELS = {
    "indeed": "Indeed", "linkedin": "LinkedIn",
    "glassdoor": "Glassdoor", "google": "Google Jobs",
    "zip_recruiter": "ZipRecruiter",
}

def _s(v) -> str:
    """NaN/None -> '' (float('nan') est truthy, `or ''` ne suffit pas)."""
    return "" if v is None or pd.isna(v) else str(v)

def scrape_with_jobspy(keyword: str, cfg: dict) -> list:
    job_type = contract_to_jobspy(cfg.get("contract_type"))

    search_term = keyword
    if cfg.get("contract_type") and cfg["contract_type"].lower() in ("alternance", "stage"):
        if "alternance" not in keyword.lower() and "stage" not in keyword.lower():
            search_term = f"{cfg['contract_type']} {keyword}"

    try:
        distance_miles = round(cfg.get("distance_km", 25) / 1.60934)
        kwargs = dict(
            site_name=cfg["jobspy_sites"],
            search_term=search_term,
            location=cfg["location"],
            distance=distance_miles,
            results_wanted=cfg["results_per_keyword"],
            hours_old=cfg["hours_old"],
            country_indeed="France",
            linkedin_fetch_description=False,
            verbose=0,
        )
        if job_type:
            kwargs["job_type"] = job_type
        df: pd.DataFrame = scrape_jobs(**kwargs)
    except Exception as e:
        print(f"  [jobspy] error: {e}")
        return []

    if df is None or df.empty:
        return []

    jobs = []
    for _, row in df.iterrows():
        sal = ""
        if pd.notna(row.get("min_amount")) and pd.notna(row.get("max_amount")):
            sal = f"{int(row['min_amount'])}–{int(row['max_amount'])} {row.get('currency','€')}/{row.get('interval','an')}"
        elif pd.notna(row.get("min_amount")):
            sal = f"À partir de {int(row['min_amount'])} {row.get('currency','€')}"

        posted = ""
        if pd.notna(row.get("date_posted")):
            try:
                posted = pd.to_datetime(row["date_posted"]).strftime("%d/%m/%Y")
            except Exception:
                posted = str(row["date_posted"])[:10]

        desc = _s(row.get("description"))[:300]

        url = _s(row.get("job_url")) or _s(row.get("job_url_direct"))

        site_raw = _s(row.get("site"))
        site_label = SITE_LABELS.get(site_raw, site_raw.title())

        title   = _s(row.get("title"))
        company = _s(row.get("company"))
        loc     = _s(row.get("location")) or cfg["location"]

        if not title or not url:
            continue

        jobs.append({
            "title":         title,
            "company":       company,
            "location":      loc,
            "salary":        sal,
            "description":   desc,
            "url":           url,
            "site":          site_label,
            "posted":        posted,
            "keyword":       keyword,
            "contract_type": cfg.get("contract_type") or "",
        })

    return jobs

def run_scraper(params: dict = None) -> int:
    init_db()
    total_new = 0

    cfg = {**CONFIG, **(params or {})}

    print(f"\nScraping - {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print(f"  Sites    : {', '.join(cfg['jobspy_sites'])}")
    print(f"  Keywords : {', '.join(cfg['keywords'])}")
    print(f"  Location : {cfg['location']}\n")

    for keyword in cfg["keywords"]:
        print(f"  [jobspy] '{keyword}'...", end=" ", flush=True)
        found = scrape_with_jobspy(keyword, cfg)
        new   = sum(1 for j in found if insert_job(j))
        total_new += new
        by_site = Counter(j["site"] for j in found)
        detail = " | ".join(f"{s}: {n}" for s, n in by_site.items())
        print(f"{len(found)} found ({detail}), {new} new")
        time.sleep(2)

    print(f"\nDone - {total_new} new listing(s) added\n")
    return total_new

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>JobBot</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{--new:#2563eb;--new-bg:#eff4ff;--int:#d97706;--int-bg:#fdf2e3;
  --app:#16a34a;--app-bg:#e9f6ee;--ign:#9ca3af;--ign-bg:#f4f4f5;
  --line:#ececec;--ctl:#d4d4d8;--t1:#18181b;--t2:#3f3f46;--t3:#52525b;--t4:#71717a;--t5:#a1a1aa;
  --gx:40px}
body{background:#fff;font-family:'Public Sans',system-ui,sans-serif;color:var(--t1)}
button,input,select{font-family:inherit}
@keyframes jb-spin{to{transform:rotate(360deg)}}
.wrap{width:100%;min-height:100vh;background:#fff}
/* ── Header ── */
.hd{position:sticky;top:0;z-index:2;display:flex;align-items:center;justify-content:space-between;
  padding:14px var(--gx);background:#fff;border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:9px}
.brand-mark{width:22px;height:22px;border-radius:5px;background:var(--t1);color:#fff;
  display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px}
.brand-name{font-weight:700;font-size:16px;letter-spacing:-.01em}
.hd-actions{display:flex;align-items:center;gap:8px}
.btn{font-size:13px;font-weight:500;padding:8px 13px;border:1px solid var(--ctl);background:#fff;
  color:var(--t2);border-radius:6px;cursor:pointer}
.btn-p{font-weight:600;padding:8px 15px;border:none;background:var(--t1);color:#fff;
  display:flex;align-items:center;gap:8px}
.btn:disabled{opacity:.7;cursor:not-allowed}
.spin{display:none;width:13px;height:13px;border:2px solid rgba(255,255,255,.3);
  border-top-color:#fff;border-radius:99px;animation:jb-spin .8s linear infinite}
/* ── Bannière ── */
.banner{margin:14px var(--gx) 0;display:none;align-items:center;gap:10px;padding:10px 14px;
  border-radius:8px;font-size:13px}
.banner.ok{background:var(--new-bg);border:1px solid #cddcff;color:#1e40af}
.banner.warn{background:var(--int-bg);border:1px solid #f3ddb5;color:#b45309}
/* ── Config ── */
.cfg{margin:14px var(--gx) 0;padding:16px;background:#fafafa;border:1px solid var(--line);
  border-radius:8px;display:grid;grid-template-columns:repeat(4,1fr);gap:14px 20px}
.full{grid-column:1/-1}
.lbl{font-size:11px;font-weight:600;line-height:1;text-transform:uppercase;letter-spacing:.06em;
  color:var(--t4);margin-bottom:7px}
.tags{display:flex;flex-wrap:wrap;gap:6px}
.tag{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;padding:4px 6px 4px 9px;
  background:#fff;border:1px solid var(--ctl);border-radius:6px}
.tag button{background:none;border:none;color:var(--t5);font-size:13px;cursor:pointer;padding:0;line-height:1}
.tag-input{flex:1;min-width:120px;font-size:12.5px;padding:4px 8px;border:1px dashed var(--ctl);
  border-radius:6px;background:transparent;outline:none}
.pills{display:flex;flex-wrap:wrap;gap:6px}
.site-cb{display:none}
.pill{font-size:12.5px;padding:5px 11px;border-radius:99px;background:#fff;color:var(--t4);
  border:1px solid var(--ctl);cursor:pointer;user-select:none}
.site-cb:checked+.pill{background:var(--t1);color:#fff;border-color:var(--t1)}
.ctl{width:100%;font-size:13px;padding:8px 10px;border:1px solid var(--ctl);border-radius:6px;
  background:#fff;color:var(--t2)}
.ctl:focus{outline:none;border-color:var(--t5)}
.selwrap{position:relative}
.selwrap select{appearance:none;-webkit-appearance:none;cursor:pointer;padding-right:26px}
.selwrap::after{content:'▾';position:absolute;right:10px;top:50%;transform:translateY(-50%);
  color:var(--t5);pointer-events:none;font-size:12px}
.duo{display:grid;grid-template-columns:1fr 1fr;gap:10px}
/* ── Autocomplétion ── */
.acwrap{position:relative}
.aclist{display:none;position:absolute;top:calc(100% + 4px);left:0;right:0;background:#fff;
  border:1px solid var(--ctl);border-radius:6px;box-shadow:0 4px 16px rgba(0,0,0,.08);
  z-index:5;max-height:220px;overflow-y:auto}
.aclist.show{display:block}
.ac-item{padding:8px 10px;font-size:13px;cursor:pointer;display:flex;justify-content:space-between;gap:8px}
.ac-item:hover,.ac-item.active{background:#fafafa}
.ac-dept{color:var(--t4);font-size:11.5px}
/* ── Stats ── */
.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;padding:16px var(--gx)}
.sc{border:1px solid var(--line);border-radius:8px;padding:10px 11px;cursor:pointer;background:#fff}
.sn{font-size:22px;font-weight:700;letter-spacing:-.02em}
.sl{font-size:11.5px;color:var(--t4);margin-top:2px}
.sc[data-k=new] .sn{color:var(--new)}
.sc[data-k=interested] .sn{color:var(--int)}
.sc[data-k=applied] .sn{color:var(--app)}
.sc[data-k=rejected] .sn{color:var(--ign)}
.sc.active{border-color:var(--t1);box-shadow:inset 0 0 0 1px var(--t1);background:#fafafa}
.sc.active .sl{font-weight:600;color:var(--t1)}
.sc[data-k=new].active{border-color:var(--new);box-shadow:inset 0 0 0 1px var(--new);background:var(--new-bg)}
.sc[data-k=new].active .sl{color:var(--new)}
.sc[data-k=interested].active{border-color:var(--int);box-shadow:inset 0 0 0 1px var(--int);background:var(--int-bg)}
.sc[data-k=interested].active .sl{color:var(--int)}
.sc[data-k=applied].active{border-color:var(--app);box-shadow:inset 0 0 0 1px var(--app);background:var(--app-bg)}
.sc[data-k=applied].active .sl{color:var(--app)}
.sc[data-k=rejected].active{border-color:var(--ign);box-shadow:inset 0 0 0 1px var(--ign);background:var(--ign-bg)}
.sc[data-k=rejected].active .sl{color:var(--t3)}
/* ── Toolbar ── */
.toolbar{display:flex;align-items:center;gap:10px;padding:0 var(--gx) 14px}
.jcount{font-size:12.5px;color:var(--t4);white-space:nowrap}
.search{flex:1;display:flex;align-items:center;gap:7px;padding:0 10px;
  border:1px solid var(--ctl);border-radius:6px;color:var(--t5)}
.search input{flex:1;border:none;outline:none;font-size:13px;padding:7px 0;background:transparent;color:var(--t2)}
.search input::placeholder{color:var(--t5)}
/* ── Liste d'offres ── */
.jlist{background:#f7f7f5;padding:6px var(--gx) 24px;display:flex;flex-direction:column;gap:16px}
.job{background:#fff;border-radius:16px;padding:20px 22px;
  box-shadow:0 4px 16px -6px rgba(0,0,0,.12),0 1px 3px rgba(0,0,0,.06)}
.job.s-new{border-left:5px solid var(--new)}
.job.s-interested{border-left:5px solid var(--int)}
.job.s-applied{border-left:5px solid var(--app)}
.job.s-rejected{border-left:5px solid var(--ign);opacity:.6}
.job.s-rejected .jtitle{text-decoration:line-through;text-decoration-color:var(--ctl)}
.jt{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.jtitle{font-weight:600;font-size:15px;letter-spacing:-.01em}
.jcomp{font-size:13px;color:var(--t3);margin-top:1px}
.badge{flex:none;font-size:11px;font-weight:600;padding:3px 9px;border-radius:99px}
.badge.new{background:var(--new-bg);color:var(--new)}
.badge.interested{background:var(--int-bg);color:var(--int)}
.badge.applied{background:var(--app-bg);color:var(--app)}
.badge.rejected{background:var(--ign-bg);color:var(--ign)}
.meta{display:flex;flex-wrap:wrap;gap:16px;margin:10px 0;font-size:12.5px;color:var(--t4)}
.msite{color:var(--t1);display:flex;align-items:center;gap:6px}
.dot{width:6px;height:6px;border-radius:99px;display:inline-block}
.jdesc{margin:0 0 11px;font-size:13px;line-height:1.5;color:var(--t3);
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.jact{display:flex;align-items:center;justify-content:space-between}
.abtns{display:flex;gap:6px}
.ab{font-size:12.5px;font-weight:500;padding:6px 11px;border:1px solid var(--ctl);background:#fff;
  border-radius:6px;cursor:pointer;color:var(--t2)}
.ab.mute{color:var(--t4)}
.ab.on-int{border-color:var(--int);background:var(--int-bg);color:var(--int)}
.ab.on-app{border-color:var(--app);background:var(--app-bg);color:var(--app)}
.ab.on-rej{border-color:var(--ign);background:var(--ign-bg);color:var(--t3)}
.jlink{font-size:12.5px;font-weight:600;color:var(--new);text-decoration:none}
.empty{text-align:center;padding:3rem 1rem;color:var(--t4);font-size:13px}
/* ── Toast ── */
/* ponytail: fixé au viewport et non au conteneur (handoff) — avec 100+ offres le bas du
   conteneur est hors écran, un toast ancré là serait invisible */
.toast{position:fixed;right:16px;bottom:16px;display:flex;align-items:center;gap:9px;
  background:var(--t1);color:#fff;font-size:12.5px;padding:10px 14px;border-radius:8px;
  box-shadow:0 8px 24px -8px rgba(0,0,0,.5);opacity:0;transform:translateY(8px);
  transition:.25s;pointer-events:none;z-index:10}
.toast.show{opacity:1;transform:translateY(0)}
.toast .ck{color:var(--app)}
</style>
</head>
<body>
<div class="wrap">
  <div class="hd">
    <div class="brand"><div class="brand-mark">J</div><span class="brand-name">JobBot</span></div>
    <div class="hd-actions">
      <button class="btn" onclick="toggleCfg()" id="cfg-toggle-btn">Configurer</button>
      <button class="btn btn-p" id="scrape-btn" onclick="runScraper()">
        <span class="spin" id="sp"></span><span id="sl">Lancer la recherche</span>
      </button>
    </div>
  </div>

  <div class="banner" id="banner"></div>

  <!-- ── Panneau de configuration ── -->
  <div class="cfg" id="cfg-panel">
    <div class="full">
      <div class="lbl">Mots-clés</div>
      <div class="tags" id="tags-box" onclick="document.getElementById('tag-input').focus()">
        <input class="tag-input" id="tag-input" placeholder="ajouter un mot-clé…" onkeydown="handleTagKey(event)">
      </div>
    </div>
    <div class="full">
      <div class="lbl">Sites</div>
      <div class="pills">
        <input type="checkbox" class="site-cb" id="cb-indeed" value="indeed" checked>
        <label class="pill" for="cb-indeed">Indeed</label>
        <input type="checkbox" class="site-cb" id="cb-linkedin" value="linkedin" checked>
        <label class="pill" for="cb-linkedin">LinkedIn</label>
        <input type="checkbox" class="site-cb" id="cb-google" value="google" checked>
        <label class="pill" for="cb-google">Google Jobs</label>
        <input type="checkbox" class="site-cb" id="cb-glassdoor" value="glassdoor">
        <label class="pill" for="cb-glassdoor">Glassdoor</label>
      </div>
    </div>
    <div>
      <div class="lbl">Type de contrat</div>
      <div class="selwrap"><select class="ctl" id="cfg-contract">
        <option value="">Tous types</option>
        <option value="cdi">CDI</option>
        <option value="cdd">CDD</option>
        <option value="alternance">Alternance</option>
        <option value="stage">Stage</option>
        <option value="freelance">Freelance</option>
      </select></div>
    </div>
    <div>
      <div class="lbl">Localisation</div>
      <div class="acwrap">
        <input class="ctl" id="cfg-location" type="text" value="Paris, France" autocomplete="off">
        <div class="aclist" id="location-suggestions"></div>
      </div>
    </div>
    <div>
      <div class="lbl">Résultats / mot-clé</div>
      <input class="ctl" id="cfg-results" type="number" value="25" min="5" max="100">
    </div>
    <div class="duo">
      <div>
        <div class="lbl">Rayon</div>
        <div class="selwrap"><select class="ctl" id="cfg-distance">
          <option value="10">10 km</option>
          <option value="25" selected>25 km</option>
          <option value="50">50 km</option>
          <option value="80">80 km</option>
          <option value="150">150 km</option>
        </select></div>
      </div>
      <div>
        <div class="lbl">Ancienneté</div>
        <div class="selwrap"><select class="ctl" id="cfg-hours">
          <option value="72">3 j</option>
          <option value="168">7 j</option>
          <option value="336">14 j</option>
          <option value="720" selected>30 j</option>
          <option value="2160">90 j</option>
        </select></div>
      </div>
    </div>
  </div>

  <!-- ── Statistiques (filtres) ── -->
  <div class="stats">
    <div class="sc active" data-k="all" id="st-all" onclick="filterBy('all')"><div class="sn" id="cn-total">—</div><div class="sl">Total</div></div>
    <div class="sc" data-k="new" id="st-new" onclick="filterBy('new')"><div class="sn" id="cn-new">—</div><div class="sl">Nouvelles</div></div>
    <div class="sc" data-k="interested" id="st-interested" onclick="filterBy('interested')"><div class="sn" id="cn-interested">—</div><div class="sl">Intéressé·e</div></div>
    <div class="sc" data-k="applied" id="st-applied" onclick="filterBy('applied')"><div class="sn" id="cn-applied">—</div><div class="sl">Postulé·e</div></div>
    <div class="sc" data-k="rejected" id="st-rejected" onclick="filterBy('rejected')"><div class="sn" id="cn-rejected">—</div><div class="sl">Ignoré</div></div>
  </div>

  <!-- ── Barre d'outils ── -->
  <div class="toolbar">
    <span class="jcount" id="jcount">Chargement…</span>
    <div class="search"><span>⌕</span><input id="search-filter" type="text"
      placeholder="Rechercher un titre, une entreprise…" oninput="applyFilters()"></div>
    <div class="selwrap"><select class="ctl" style="width:auto" id="date-filter" onchange="applyFilters()">
      <option value="0">Toutes dates</option>
      <option value="3">3 derniers jours</option>
      <option value="7">7 derniers jours</option>
      <option value="14">2 dernières semaines</option>
      <option value="30">30 derniers jours</option>
      <option value="90">3 derniers mois</option>
    </select></div>
  </div>

  <div class="jlist" id="jlist"><div class="empty">Chargement…</div></div>
</div>

<div class="toast" id="toast"></div>

<script>
// ── État ────────────────────────────────────────────────────────────────────
const SL={new:'Nouvelle',interested:'Intéressé·e',applied:'Postulé·e',rejected:'Ignoré'};
const DOT={'Indeed':'#2557a7','LinkedIn':'#0a66c2','Google Jobs':'#1a73e8','Glassdoor':'#0caa41'};
const CT={cdi:'CDI',cdd:'CDD',alternance:'Alternance',stage:'Stage',freelance:'Freelance'};
let filter='all', allJobs=[], cfgOpen=true;
let keywords=[];

function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}

// ── Initialisation ──────────────────────────────────────────────────────────
async function init(){
  try{
    const cfg=await(await fetch('/api/config')).json();
    keywords=[...cfg.keywords];
    renderTags();
    document.querySelectorAll('.site-cb').forEach(cb=>{
      cb.checked=cfg.jobspy_sites.includes(cb.value);
    });
    document.getElementById('cfg-location').value=cfg.location||'Paris, France';
    document.getElementById('cfg-results').value=cfg.results_per_keyword||25;
    document.getElementById('cfg-distance').value=String(cfg.distance_km||25);
    document.getElementById('cfg-hours').value=String(cfg.hours_old||720);
    document.getElementById('cfg-contract').value=cfg.contract_type||'';
  }catch(e){console.warn('Config load error:',e);}
  load();
}

// ── Tags (keywords) ─────────────────────────────────────────────────────────
function renderTags(){
  const box=document.getElementById('tags-box');
  const input=document.getElementById('tag-input');
  box.querySelectorAll('.tag').forEach(t=>t.remove());
  keywords.forEach((kw,i)=>{
    const span=document.createElement('span');
    span.className='tag';
    span.innerHTML=esc(kw)+'<button onclick="removeTag('+i+')" tabindex="-1">✕</button>';
    box.insertBefore(span,input);
  });
}
function addTag(val){
  val=val.trim();
  if(val&&!keywords.includes(val)){keywords.push(val);renderTags();}
  document.getElementById('tag-input').value='';
}
function removeTag(i){keywords.splice(i,1);renderTags();}
function handleTagKey(e){
  if(e.key==='Enter'||e.key===','){e.preventDefault();addTag(e.target.value);}
  else if(e.key==='Backspace'&&e.target.value===''&&keywords.length){
    keywords.pop();renderTags();
  }
}

// ── Config panel toggle ──────────────────────────────────────────────────────
function toggleCfg(){
  cfgOpen=!cfgOpen;
  document.getElementById('cfg-panel').style.display=cfgOpen?'grid':'none';
  document.getElementById('cfg-toggle-btn').textContent=cfgOpen?'Masquer':'Configurer';
}

// ── Lire la config du dashboard ──────────────────────────────────────────────
function getSearchParams(){
  const sites=[...document.querySelectorAll('.site-cb:checked')].map(cb=>cb.value);
  return{
    keywords:            keywords,
    jobspy_sites:        sites,
    location:            document.getElementById('cfg-location').value||'Paris, France',
    results_per_keyword: parseInt(document.getElementById('cfg-results').value)||25,
    distance_km:         parseInt(document.getElementById('cfg-distance').value)||25,
    hours_old:           parseInt(document.getElementById('cfg-hours').value)||720,
    contract_type:       document.getElementById('cfg-contract').value||null,
  };
}

// ── Chargement des offres ────────────────────────────────────────────────────
async function load(){
  const[jr,sr]=await Promise.all([fetch('/api/jobs?status='+filter),fetch('/api/stats')]);
  allJobs=await jr.json();
  const stats=await sr.json();
  ['total','new','interested','applied','rejected'].forEach(k=>
    document.getElementById('cn-'+k).textContent=stats[k]||0);
  document.querySelectorAll('.sc').forEach(c=>c.classList.remove('active'));
  document.getElementById('st-'+(filter==='all'?'all':filter))?.classList.add('active');
  applyFilters();
}

// ── Filtres texte + date ─────────────────────────────────────────────────────
function parseDate(str){
  if(!str) return null;
  str=str.trim();
  let m=str.match(/^(\d{2})\/(\d{2})\/(\d{4})/);
  if(m) return new Date(+m[3],+m[2]-1,+m[1]);
  m=str.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if(m) return new Date(+m[1],+m[2]-1,+m[3]);
  return null;
}
function rel(str){
  const d=parseDate(str);
  if(!d) return '';
  const n=Math.floor((Date.now()-d.getTime())/864e5);
  return n<=0?"aujourd'hui":'il y a '+n+' j';
}
function applyFilters(){
  const text=document.getElementById('search-filter').value.toLowerCase();
  const days=parseInt(document.getElementById('date-filter').value)||0;
  const cutoff=days>0?new Date(Date.now()-days*864e5):null;
  const filtered=allJobs.filter(j=>{
    if(text&&!(j.title+j.company+j.keyword).toLowerCase().includes(text)) return false;
    if(cutoff){
      const d=parseDate(j.posted)||parseDate(j.scan_date);
      if(d&&d<cutoff) return false;
    }
    return true;
  });
  render(filtered);
}

// ── Rendu des offres ─────────────────────────────────────────────────────────
function render(jobs){
  document.getElementById('jcount').textContent=jobs.length+' offre'+(jobs.length>1?'s':'');
  const list=document.getElementById('jlist');
  if(!jobs.length){
    list.innerHTML='<div class="empty">Aucune offre ici.</div>';
    return;
  }
  list.innerHTML=jobs.map(j=>{
    const hasUrl=j.url&&j.url.startsWith('http');
    const meta=[`<span class="msite"><span class="dot" style="background:${DOT[j.site]||'#9ca3af'}"></span>${esc(j.site||'')}</span>`];
    if(j.location) meta.push(`<span>${esc(j.location)}</span>`);
    if(j.contract_type) meta.push(`<span>${esc(CT[j.contract_type]||j.contract_type)}</span>`);
    if(j.salary) meta.push(`<span>${esc(j.salary)}</span>`);
    if(j.keyword) meta.push(`<span>${esc(j.keyword)}</span>`);
    const when=rel(j.posted)||rel(j.scan_date);
    if(when) meta.push(`<span>${when}</span>`);
    const rej=j.status==='rejected';
    return`<div class="job s-${j.status}">
  <div class="jt">
    <div><div class="jtitle">${esc(j.title)}</div><div class="jcomp">${esc(j.company||'—')}</div></div>
    <span class="badge ${j.status}">${SL[j.status]}</span>
  </div>
  <div class="meta">${meta.join('')}</div>
  ${j.description?`<p class="jdesc">${esc(j.description)}</p>`:''}
  <div class="jact">
    <div class="abtns">
      <button class="ab ${j.status==='interested'?'on-int':''}" onclick="setStatus(${j.id},'interested')">⭐ Intéressé·e</button>
      <button class="ab ${j.status==='applied'?'on-app':''}" onclick="setStatus(${j.id},'applied')">✅ Postulé·e</button>
      ${rej?`<button class="ab on-rej" onclick="setStatus(${j.id},'new')">↩ Rétablir</button>`
           :`<button class="ab mute" onclick="setStatus(${j.id},'rejected')">✗ Ignorer</button>`}
    </div>
    ${hasUrl?`<a href="${esc(j.url)}" target="_blank" class="jlink">Voir l'offre →</a>`:''}
  </div>
</div>`;}).join('');
}

async function setStatus(id,status){
  await fetch('/api/jobs/'+id+'/status',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({status})});
  toast({new:'Offre rétablie',interested:'Marqué « Intéressé·e »',
    applied:'Marqué « Postulé·e »',rejected:'Marqué « Ignoré »'}[status]);
  load();
}
function filterBy(s){filter=(filter===s)?'all':s;load();}

async function runScraper(){
  if(keywords.length===0){toast('Ajoute au moins un mot-clé');return;}
  const sites=[...document.querySelectorAll('.site-cb:checked')].map(cb=>cb.value);
  if(sites.length===0){toast('Sélectionne au moins un site');return;}
  const btn=document.getElementById('scrape-btn');
  btn.disabled=true;
  document.getElementById('sp').style.display='inline-block';
  document.getElementById('sl').textContent='Recherche en cours…';
  try{
    const params=getSearchParams();
    const d=await(await fetch('/api/scrape',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(params)
    })).json();
    const n=d.new_count;
    showBanner('ok', n>0
      ?`<span>✦</span><span><strong>${n} nouvelle${n>1?'s':''} offre${n>1?'s':''}</strong> ajoutée${n>1?'s':''} depuis la dernière recherche · à l'instant</span>`
      :`<span>✦</span><span>Aucune nouvelle offre depuis la dernière recherche</span>`);
    load();
  }catch(e){showBanner('warn','<span>⚠</span><span>'+esc(e.message)+'</span>');}
  finally{
    btn.disabled=false;
    document.getElementById('sp').style.display='none';
    document.getElementById('sl').textContent='Lancer la recherche';
  }
}

function showBanner(type,html){
  const b=document.getElementById('banner');
  b.className='banner '+type;b.innerHTML=html;b.style.display='flex';
  setTimeout(()=>b.style.display='none',8000);
}
function toast(msg){
  const t=document.getElementById('toast');
  t.innerHTML='<span class="ck">✓</span>'+esc(msg);
  t.classList.add('show');
  setTimeout(()=>t.classList.remove('show'),2500);
}

// ── Autocomplete villes (API geo.api.gouv.fr, gratuite, sans clé) ────────────
let acTimer=null, acIndex=-1, acItems=[];
const locInput=document.getElementById('cfg-location');
const acList=document.getElementById('location-suggestions');

locInput.addEventListener('input',()=>{
  const q=locInput.value.trim();
  clearTimeout(acTimer);
  if(q.length<2){hideAc();return;}
  acTimer=setTimeout(()=>fetchCities(q),200);
});

locInput.addEventListener('keydown',(e)=>{
  if(!acList.classList.contains('show')) return;
  const items=[...acList.querySelectorAll('.ac-item')];
  if(e.key==='ArrowDown'){e.preventDefault();acIndex=Math.min(acIndex+1,items.length-1);highlightAc(items);}
  else if(e.key==='ArrowUp'){e.preventDefault();acIndex=Math.max(acIndex-1,0);highlightAc(items);}
  else if(e.key==='Enter'){if(acIndex>=0&&items[acIndex]){e.preventDefault();items[acIndex].click();}}
  else if(e.key==='Escape'){hideAc();}
});

document.addEventListener('click',(e)=>{
  if(!e.target.closest('.acwrap')) hideAc();
});

function highlightAc(items){
  items.forEach((it,i)=>it.classList.toggle('active',i===acIndex));
  if(items[acIndex]) items[acIndex].scrollIntoView({block:'nearest'});
}

async function fetchCities(q){
  try{
    const url='https://geo.api.gouv.fr/communes?nom='+encodeURIComponent(q)+
      '&fields=nom,departement,codesPostaux&boost=population&limit=8';
    const res=await fetch(url);
    const data=await res.json();
    acItems=data;
    renderAc(data);
  }catch(e){hideAc();}
}

function renderAc(cities){
  acIndex=-1;
  if(!cities.length){hideAc();return;}
  acList.innerHTML=cities.map((c,i)=>{
    const dept=c.departement?c.departement.nom:'';
    return`<div class="ac-item" data-i="${i}">
      <span>${esc(c.nom)}</span>
      <span class="ac-dept">${esc(dept)}</span>
    </div>`;
  }).join('');
  acList.querySelectorAll('.ac-item').forEach(el=>{
    el.addEventListener('click',()=>{
      const c=acItems[+el.dataset.i];
      locInput.value=c.nom+', France';
      hideAc();
    });
  });
  acList.classList.add('show');
}

function hideAc(){
  acList.classList.remove('show');
  acList.innerHTML='';
  acIndex=-1;
}

init();
</script>
</body>
</html>"""



# ══════════════════════════════════════════════════════════════════════════════
#  FLASK
# ══════════════════════════════════════════════════════════════════════════════

app = Flask(__name__)

@app.route("/")
def index():
    return render_template_string(DASHBOARD_HTML)

@app.route("/api/jobs")
def api_jobs():
    return jsonify(get_jobs(request.args.get("status", "all")))

@app.route("/api/stats")
def api_stats():
    return jsonify(get_stats())

@app.route("/api/jobs/<int:job_id>/status", methods=["POST"])
def api_update_status(job_id):
    status = (request.get_json() or {}).get("status")
    if status not in ("new", "interested", "applied", "rejected"):
        return jsonify({"error": "invalide"}), 400
    update_status(job_id, status)
    return jsonify({"ok": True})

@app.route("/api/scrape", methods=["POST"])
def api_scrape():
    params = request.get_json(silent=True) or {}
    n = run_scraper(params if params else None)
    return jsonify({"ok": True, "new_count": n})

@app.route("/api/config")
def api_config():
    """Retourne la config courante pour pré-remplir le dashboard."""
    return jsonify({
        "keywords":            CONFIG["keywords"],
        "jobspy_sites":        CONFIG["jobspy_sites"],
        "location":            CONFIG["location"],
        "results_per_keyword": CONFIG["results_per_keyword"],
        "distance_km":         CONFIG.get("distance_km", 25),
        "hours_old":           CONFIG["hours_old"],
        "contract_type":       CONFIG.get("contract_type") or "",
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scrape", action="store_true", help="Scraper sans dashboard")
    parser.add_argument("--port",   type=int, default=5000)
    args = parser.parse_args()

    init_db()

    if args.scrape:
        run_scraper()
    else:
        url = f"http://localhost:{args.port}"
        print(f"\n🚀  JobBot Dashboard → {url}")
        print(f"    Ctrl+C pour stopper\n")
        threading.Timer(1.0, webbrowser.open, [url]).start()
        app.run(host="127.0.0.1", port=args.port, debug=False)
