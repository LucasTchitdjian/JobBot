"""
JobBot - Veille emploi et alternance

Installation: pip install python-jobspy pandas requests flask
Lancement:    python jobbot.py
Dashboard:    http://localhost:5000
"""

import argparse
import sqlite3
import time
from datetime import datetime

import pandas as pd
import requests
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

    # Inscription : https://api.apprentissage.beta.gouv.fr/compte/profil
    "lba_api_key": "",

    "db_path": "jobbot.db",
}

_CITIES = {
    "paris": (48.8566, 2.3522), "lyon": (45.7640, 4.8357),
    "marseille": (43.2965, 5.3698), "bordeaux": (44.8378, -0.5792),
    "lille": (50.6292, 3.0573), "toulouse": (43.6047, 1.4442),
    "nantes": (47.2184, -1.5536), "strasbourg": (48.5734, 7.7521),
    "montpellier": (43.6110, 3.8767), "rennes": (48.1147, -1.6794),
    "nice": (43.7102, 7.2620), "grenoble": (45.1885, 5.7245),
}

_ROME = {
    "cyber": "M1802", "cybersécurité": "M1802", "sécurité": "M1802",
    "soc": "M1802", "pentest": "M1802", "secops": "M1802,M1801",
    "cloud": "M1801,M1810", "devsecops": "M1802,M1810",
    "réseau": "M1801", "devops": "M1810",
    "développeur": "M1805,M1810", "web": "M1805,M1810",
    "react": "M1805,M1810", "javascript": "M1805,M1810",
    "python": "M1805,M1810", "data": "M1805,M1803",
    "marketing": "M1703,M1705", "commercial": "D1402,D1407",
    "rh": "M1501,M1502",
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

def geocode(location: str) -> tuple:
    key = location.lower().split(",")[0].strip()
    if key in _CITIES:
        return _CITIES[key]
    try:
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": location, "format": "json", "limit": 1},
            headers={"User-Agent": "JobBot/1.0"},
            timeout=8,
        )
        d = r.json()
        if d:
            return float(d[0]["lat"]), float(d[0]["lon"])
    except Exception:
        pass
    return 48.8566, 2.3522

def get_romes(keyword: str) -> str:
    kw = keyword.lower()
    for k, v in _ROME.items():
        if k in kw:
            return v
    return "M1805,M1810"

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
    "zip_recruiter": "ZipRecruiter", "hellowork": "HelloWork",
}

def scrape_with_jobspy(keyword: str) -> list:
    job_type = contract_to_jobspy(CONFIG.get("contract_type"))

    search_term = keyword
    if CONFIG.get("contract_type") and CONFIG["contract_type"].lower() in ("alternance", "stage"):
        if "alternance" not in keyword.lower() and "stage" not in keyword.lower():
            search_term = f"{CONFIG['contract_type']} {keyword}"

    try:
        distance_miles = round(CONFIG.get("distance_km", 25) / 1.60934)
        kwargs = dict(
            site_name=CONFIG["jobspy_sites"],
            search_term=search_term,
            location=CONFIG["location"],
            distance=distance_miles,
            results_wanted=CONFIG["results_per_keyword"],
            hours_old=CONFIG["hours_old"],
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

        desc = str(row.get("description") or "")
        desc = desc[:300] if desc else ""

        url = str(row.get("job_url") or row.get("job_url_direct") or "")

        site_raw = str(row.get("site") or "")
        site_label = SITE_LABELS.get(site_raw, site_raw.title())

        title   = str(row.get("title") or "")
        company = str(row.get("company") or "")
        loc     = str(row.get("location") or CONFIG["location"])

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
            "contract_type": CONFIG.get("contract_type") or "",
        })

    return jobs

def _parse_lba_item(item: dict, keyword: str, default_location: str, label: str) -> dict | None:
    offer     = item.get("offer")
    workplace = item.get("workplace")
    if offer and workplace:
        loc_data = workplace.get("location", {}) or {}
        address  = loc_data.get("address", {}) or {}
        apply_   = item.get("apply", {}) or {}
        pub      = item.get("publication", {}) or {}
        return {
            "title":         offer.get("title") or f"Alternance {keyword}",
            "company":       workplace.get("brand") or workplace.get("name") or "",
            "location":      address.get("city") or default_location,
            "salary":        "",
            "description":   (offer.get("description") or "")[:300],
            "url":           apply_.get("url") or "",
            "site":          label,
            "posted":        (pub.get("creation") or "")[:10],
            "keyword":       keyword,
            "contract_type": "alternance",
        }

    j       = item.get("job", {}) or {}
    company = item.get("company", {}) or {}
    place   = item.get("place", {}) or {}
    sal     = j.get("salary") or {}
    return {
        "title":       j.get("title") or f"Alternance {keyword}",
        "company":     company.get("name") or "",
        "location":    place.get("city") or default_location,
        "salary":      sal.get("label", "") if isinstance(sal, dict) else "",
        "description": (j.get("description") or "")[:300],
        "url":         (item.get("apply", {}) or {}).get("url") or item.get("url") or "",
        "site":        label,
        "posted":      (j.get("creationDate") or "")[:10],
        "keyword":     keyword,
    }

def scrape_lba(keyword: str) -> list:
    if not CONFIG["lba_api_key"]:
        return []

    lat, lon = geocode(CONFIG["location"])
    romes    = get_romes(keyword)
    headers  = {
        "Accept": "application/json",
        "Authorization": f"Bearer {CONFIG['lba_api_key']}",
    }

    endpoints = [
        ("https://api.apprentissage.beta.gouv.fr/api/v1/jobs/search",
         {"romes": romes, "longitude": lon, "latitude": lat, "radius": 30, "caller": "alternancebot"}),
        ("https://labonnealternance.apprentissage.beta.gouv.fr/api/V1/jobs",
         {"romes": romes, "longitude": lon, "latitude": lat, "radius": 30, "caller": "alternancebot"}),
    ]

    data = None
    for url, params in endpoints:
        try:
            r = requests.get(url, params=params, headers=headers, timeout=15)
            if r.status_code == 200:
                data = r.json()
                break
            elif r.status_code in (401, 403):
                print(f"  [lba] error {r.status_code} - invalid or expired key")
                return []
        except Exception as e:
            print(f"  [lba] error: {e}")

    if not data:
        return []

    jobs = []

    for item in data.get("jobs", []):
        p = _parse_lba_item(item, keyword, CONFIG["location"], "La Bonne Alternance")
        if p and p.get("url"):
            jobs.append(p)

    if not jobs:
        for section, label in [
            ("matchaJobs",   "La Bonne Alternance"),
            ("peJobs",       "France Travail (LBA)"),
        ]:
            for item in (data.get(section) or {}).get("results", []):
                p = _parse_lba_item(item, keyword, CONFIG["location"], label)
                if p and p.get("url"):
                    jobs.append(p)

    return jobs

def run_scraper(params: dict = None) -> int:
    init_db()
    total_new = 0

    cfg = {**CONFIG, **(params or {})}
    lba_configured = bool(cfg.get("lba_api_key") or CONFIG["lba_api_key"])

    print(f"\nScraping - {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print(f"  Sites    : {', '.join(cfg['jobspy_sites'])}")
    print(f"  Keywords : {', '.join(cfg['keywords'])}")
    print(f"  Location : {cfg['location']}\n")

    _prev = {k: CONFIG[k] for k in ("jobspy_sites","location","results_per_keyword","distance_km","hours_old","contract_type") if k in CONFIG}
    CONFIG.update({
        "jobspy_sites":         cfg["jobspy_sites"],
        "location":             cfg["location"],
        "results_per_keyword":  cfg.get("results_per_keyword", CONFIG["results_per_keyword"]),
        "distance_km":          cfg.get("distance_km", CONFIG.get("distance_km", 25)),
        "hours_old":            cfg.get("hours_old", CONFIG["hours_old"]),
        "contract_type":        cfg.get("contract_type", CONFIG.get("contract_type")),
    })

    try:
        for keyword in cfg["keywords"]:
            # ── JobSpy ────────────────────────────────────────────────────────
            print(f"  [jobspy] '{keyword}'...", end=" ", flush=True)
            found = scrape_with_jobspy(keyword)
            new   = sum(1 for j in found if insert_job(j))
            total_new += new
            by_site = {}
            for j in found:
                by_site[j["site"]] = by_site.get(j["site"], 0) + 1
            detail = " | ".join(f"{s}: {n}" for s, n in by_site.items())
            print(f"{len(found)} found ({detail}), {new} new")

            # ── LBA ───────────────────────────────────────────────────────────
            if lba_configured and "lba" in cfg["jobspy_sites"]:
                print(f"  [lba]    '{keyword}'...", end=" ", flush=True)
                found_lba = scrape_lba(keyword)
                new_lba   = sum(1 for j in found_lba if insert_job(j))
                total_new += new_lba
                print(f"{len(found_lba)} found, {new_lba} new")

            time.sleep(2)
    finally:
        CONFIG.update(_prev)  # Restaurer CONFIG

    print(f"\nDone - {total_new} new listing(s) added\n")
    return total_new

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>JobBot</title>
<style>
:root{--bg:#f2f1ec;--surface:#fff;--border:#e3e2dc;--text:#181816;--muted:#6b6b67;
  --blue:#1d4ed8;--blue-lt:#dbeafe;--violet:#6d28d9;--violet-lt:#ede9fe;
  --green:#15803d;--green-lt:#dcfce7;--gray-lt:#f3f4f6;--r:10px;}
*{box-sizing:border-box;margin:0;padding:0;}
body{font-family:'Segoe UI',system-ui,sans-serif;background:var(--bg);color:var(--text);min-height:100vh;}
.hd{background:var(--surface);border-bottom:1px solid var(--border);padding:0 1.5rem;
  display:flex;align-items:center;justify-content:space-between;height:54px;
  position:sticky;top:0;z-index:100;}
.logo{font-size:14px;font-weight:700;}
.hd-actions{display:flex;align-items:center;gap:8px;}
.btn{padding:7px 14px;border-radius:8px;border:1px solid var(--border);background:var(--surface);
  color:var(--text);font-size:13px;font-weight:500;cursor:pointer;
  display:inline-flex;align-items:center;gap:6px;transition:.15s;}
.btn:hover{background:var(--bg);}.btn:disabled{opacity:.6;cursor:not-allowed;}
.btn-p{background:var(--text);color:#fff;border-color:transparent;}
.btn-p:hover:not(:disabled){background:#333;}
.btn-sm{padding:4px 10px;font-size:12px;}
.spin{display:none;width:14px;height:14px;border:2px solid rgba(255,255,255,.3);
  border-top-color:#fff;border-radius:50%;animation:rot .7s linear infinite;}
@keyframes rot{to{transform:rotate(360deg)}}
.main{max-width:1150px;margin:0 auto;padding:1.25rem 1.5rem;}
/* Config panel */
.cfg{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);
  padding:1.25rem;margin-bottom:1.25rem;}
.cfg-title{font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.07em;
  color:var(--muted);margin-bottom:1rem;display:flex;align-items:center;justify-content:space-between;}
.cfg-grid{display:grid;grid-template-columns:1fr 1fr auto 180px 150px;gap:1rem;align-items:start;}
.cfg-label{font-size:12px;font-weight:500;color:var(--muted);margin-bottom:6px;display:block;}
.cfg-input{width:100%;padding:7px 10px;border-radius:6px;border:1px solid var(--border);
  font-size:13px;background:var(--surface);font-family:inherit;}
.cfg-input:focus{outline:none;border-color:#999;}
.autocomplete-wrap{position:relative;}
.autocomplete-list{display:none;position:absolute;top:calc(100% + 4px);left:0;right:0;
  background:var(--surface);border:1px solid var(--border);border-radius:8px;
  box-shadow:0 4px 16px rgba(0,0,0,.08);z-index:200;max-height:220px;overflow-y:auto;}
.autocomplete-list.show{display:block;}
.ac-item{padding:8px 12px;font-size:13px;cursor:pointer;display:flex;justify-content:space-between;gap:8px;}
.ac-item:hover,.ac-item.active{background:var(--bg);}
.ac-item .ac-dept{color:var(--muted);font-size:11px;}
.tags{display:flex;flex-wrap:wrap;gap:5px;padding:6px 8px;border:1px solid var(--border);
  border-radius:6px;background:var(--surface);min-height:36px;cursor:text;}
.tags:focus-within{border-color:#999;}
.tag{display:inline-flex;align-items:center;gap:4px;background:var(--blue-lt);color:var(--blue);
  border-radius:99px;padding:2px 8px;font-size:12px;font-weight:500;white-space:nowrap;}
.tag button{background:none;border:none;cursor:pointer;color:inherit;opacity:.6;
  font-size:13px;line-height:1;padding:0;display:flex;}
.tag button:hover{opacity:1;}
.tag-input{border:none;outline:none;font-size:13px;min-width:120px;flex:1;background:transparent;font-family:inherit;}
.sites-grid{display:flex;flex-wrap:wrap;gap:6px;}
.site-cb{display:none;}
.site-label{display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border-radius:6px;
  border:1px solid var(--border);font-size:12px;font-weight:500;cursor:pointer;
  background:var(--surface);transition:.15s;user-select:none;}
.site-label:hover{background:var(--bg);}
.site-cb:checked+.site-label{background:var(--blue-lt);border-color:#93c5fd;color:var(--blue);}
/* Stats */
.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:10px;margin-bottom:1.25rem;}
.sc{background:var(--surface);border:1.5px solid var(--border);border-radius:var(--r);
  padding:.75rem 1rem;text-align:center;cursor:pointer;transition:.15s;}
.sc:hover{border-color:#aaa;}.sc.active{border-color:var(--text);box-shadow:0 0 0 1px var(--text);}
.sn{font-size:1.6rem;font-weight:700;}
.sl{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:500;}
.c-new .sn{color:var(--blue);}.c-int .sn{color:var(--violet);}
.c-app .sn{color:var(--green);}.c-rej .sn{color:var(--muted);}
.banner{border-radius:8px;padding:10px 14px;font-size:13px;font-weight:500;
  margin-bottom:1rem;display:none;align-items:center;gap:8px;}
.ok{background:var(--green-lt);border:1px solid #86efac;color:var(--green);}
.warn{background:#fef3c7;border:1px solid #fcd34d;color:#b45309;}
.toolbar{display:flex;align-items:center;gap:8px;margin-bottom:.75rem;}
.jcount{font-size:13px;color:var(--muted);flex:1;}
.fi{padding:6px 10px;border-radius:6px;border:1px solid var(--border);
  font-size:13px;background:var(--surface);font-family:inherit;}
.fi:focus{outline:none;border-color:#999;}
.jlist{display:flex;flex-direction:column;gap:10px;}
.jc{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);
  padding:1.25rem;transition:border-color .15s;border-left:3px solid transparent;}
.jc:hover{border-color:#c0bfba;}
.jc.s-new{border-left-color:var(--blue);}.jc.s-interested{border-left-color:var(--violet);}
.jc.s-applied{border-left-color:var(--green);}.jc.s-rejected{opacity:.4;}
.jt{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem;margin-bottom:8px;}
.jtitle{font-size:15px;font-weight:600;margin-bottom:3px;}.jcomp{font-size:13px;color:var(--muted);}
.badges{display:flex;flex-wrap:wrap;gap:5px;margin-bottom:10px;}
.b{font-size:11px;font-weight:500;padding:3px 8px;border-radius:99px;}
.b-indeed{background:#fef9c3;color:#a16207;}.b-linkedin{background:#dbeafe;color:#1d4ed8;}
.b-google{background:#fce7f3;color:#be185d;}.b-glassdoor{background:#d1fae5;color:#065f46;}
.b-lba{background:#dcfce7;color:#15803d;}.b-ft{background:#d1fae5;color:#065f46;}
.b-loc{background:var(--gray-lt);color:#374151;}.b-sal{background:#fef3c7;color:#b45309;}
.b-date{background:var(--gray-lt);color:var(--muted);}.b-kw{background:var(--blue-lt);color:var(--blue);}.b-ct{background:#f0fdf4;color:#15803d;font-weight:600;}
.b-new{background:var(--blue-lt);color:var(--blue);}.b-int{background:var(--violet-lt);color:var(--violet);}
.b-app{background:var(--green-lt);color:var(--green);}.b-rej{background:var(--gray-lt);color:var(--muted);}
.jdesc{font-size:13px;color:var(--muted);line-height:1.6;margin-bottom:12px;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;}
.jactions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}
.ab{padding:5px 12px;border-radius:6px;border:1px solid var(--border);background:var(--surface);
  font-size:12px;font-weight:500;cursor:pointer;transition:.15s;}
.ab:hover{background:var(--bg);}
.ab.a-int{background:var(--violet-lt);border-color:#a78bfa;color:var(--violet);}
.ab.a-app{background:var(--green-lt);border-color:#86efac;color:var(--green);}
.ab.a-rej{background:var(--gray-lt);border-color:#d1d5db;color:var(--muted);}
.jlink{font-size:13px;color:var(--blue);display:inline-flex;align-items:center;gap:4px;margin-left:auto;text-decoration:none;}
.jlink:hover{text-decoration:underline;}
.empty{text-align:center;padding:4rem 1rem;color:var(--muted);}
.empty-icon{font-size:2.5rem;margin-bottom:1rem;opacity:.3;}
.toast{position:fixed;bottom:1.5rem;right:1.5rem;background:var(--text);color:#fff;
  padding:10px 16px;border-radius:8px;font-size:13px;font-weight:500;
  opacity:0;transform:translateY(8px);transition:.25s;z-index:999;pointer-events:none;}
.toast.show{opacity:1;transform:translateY(0);}
</style>
</head>
<body>
<div class="hd">
  <div class="logo">🔍 JobBot</div>
  <div class="hd-actions">
    <button class="btn" onclick="toggleCfg()" id="cfg-toggle-btn">⚙️ Configurer</button>
    <button class="btn btn-p" id="scrape-btn" onclick="runScraper()">
      <span id="si">▶</span><span class="spin" id="sp"></span>
      <span id="sl">Lancer la recherche</span>
    </button>
  </div>
</div>

<div class="main">
  <!-- ── Panneau de configuration ── -->
  <div class="cfg" id="cfg-panel">
    <div class="cfg-title">
      <span>Paramètres de recherche</span>
    </div>
    <div class="cfg-grid">

      <!-- Keywords -->
      <div>
        <label class="cfg-label">Mots-clés</label>
        <div class="tags" id="tags-box" onclick="document.getElementById('tag-input').focus()">
          <input class="tag-input" id="tag-input" placeholder="Ajouter un mot-clé…"
            onkeydown="handleTagKey(event)" />
        </div>
        <div style="font-size:11px;color:var(--muted);margin-top:4px">Entrée ou virgule pour valider</div>
      </div>

      <!-- Sites -->
      <div>
        <label class="cfg-label">Sites</label>
        <div class="sites-grid" id="sites-grid">
          <input type="checkbox" class="site-cb" id="cb-indeed" value="indeed" checked>
          <label class="site-label" for="cb-indeed">Indeed</label>
          <input type="checkbox" class="site-cb" id="cb-linkedin" value="linkedin" checked>
          <label class="site-label" for="cb-linkedin">LinkedIn</label>
          <input type="checkbox" class="site-cb" id="cb-google" value="google" checked>
          <label class="site-label" for="cb-google">Google Jobs</label>
          <input type="checkbox" class="site-cb" id="cb-glassdoor" value="glassdoor">
          <label class="site-label" for="cb-glassdoor">Glassdoor</label>
          <input type="checkbox" class="site-cb" id="cb-glassdoor" value="glassdoor">
          <label class="site-label" for="cb-glassdoor">Glassdoor</label>
          <input type="checkbox" class="site-cb" id="cb-hellowork" value="hellowork">
          <label class="site-label" for="cb-hellowork">HelloWork</label>
          <input type="checkbox" class="site-cb" id="cb-lba" value="lba">
          <label class="site-label" for="cb-lba">🇫🇷 LBA</label>
        </div>
      </div>

      <!-- Type de contrat -->
      <div>
        <label class="cfg-label">Type de contrat</label>
        <select class="cfg-input" id="cfg-contract">
          <option value="">Tous types</option>
          <option value="alternance">Alternance</option>
          <option value="stage">Stage</option>
          <option value="cdi">CDI</option>
          <option value="cdd">CDD</option>
          <option value="freelance">Freelance</option>
        </select>
      </div>

      <!-- Localisation -->
      <div>
        <label class="cfg-label">Localisation</label>
        <div class="autocomplete-wrap">
          <input class="cfg-input" id="cfg-location" type="text" value="Paris, France" autocomplete="off">
          <div class="autocomplete-list" id="location-suggestions"></div>
        </div>
        <label class="cfg-label" style="margin-top:10px">Résultats / mot-clé</label>
        <input class="cfg-input" id="cfg-results" type="number" value="25" min="5" max="100">
        <label class="cfg-label" style="margin-top:10px">Rayon de recherche</label>
        <select class="cfg-input" id="cfg-distance">
          <option value="10">10 km</option>
          <option value="25" selected>25 km</option>
          <option value="50">50 km</option>
          <option value="80">80 km</option>
          <option value="150">150 km</option>
        </select>
      </div>

      <!-- Ancienneté -->
      <div>
        <label class="cfg-label">Ancienneté max</label>
        <select class="cfg-input" id="cfg-hours">
          <option value="72">3 jours</option>
          <option value="168">7 jours</option>
          <option value="336">2 semaines</option>
          <option value="720" selected>30 jours</option>
          <option value="2160">3 mois</option>
        </select>
      </div>

    </div>
  </div>

  <div class="banner" id="banner"></div>

  <!-- ── Statistiques ── -->
  <div class="stats">
    <div class="sc active" id="st-all" onclick="filterBy('all')"><div class="sn" id="cn-total">—</div><div class="sl">Total</div></div>
    <div class="sc c-new" id="st-new" onclick="filterBy('new')"><div class="sn" id="cn-new">—</div><div class="sl">Nouvelles</div></div>
    <div class="sc c-int" id="st-interested" onclick="filterBy('interested')"><div class="sn" id="cn-interested">—</div><div class="sl">Intéressé·e</div></div>
    <div class="sc c-app" id="st-applied" onclick="filterBy('applied')"><div class="sn" id="cn-applied">—</div><div class="sl">Postulé·e</div></div>
    <div class="sc c-rej" id="st-rejected" onclick="filterBy('rejected')"><div class="sn" id="cn-rejected">—</div><div class="sl">Ignoré</div></div>
  </div>

  <!-- ── Barre de filtres ── -->
  <div class="toolbar">
    <span class="jcount" id="jcount">Chargement…</span>
    <input class="fi" style="width:220px" id="search-filter" type="text"
      placeholder="🔎 Titre, entreprise…" oninput="applyFilters()">
    <select class="fi" style="cursor:pointer" id="date-filter" onchange="applyFilters()">
      <option value="0">📅 Toutes dates</option>
      <option value="3">3 derniers jours</option>
      <option value="7">7 derniers jours</option>
      <option value="14">2 dernières semaines</option>
      <option value="30">30 derniers jours</option>
      <option value="90">3 derniers mois</option>
    </select>
  </div>

  <div class="jlist" id="jlist"><div class="empty"><div class="empty-icon">📋</div><p>Chargement…</p></div></div>
</div>

<div class="toast" id="toast"></div>

<script>
// ── État ────────────────────────────────────────────────────────────────────
const SL={new:'Nouvelle',interested:'Intéressé·e',applied:'Postulé·e',rejected:'Ignoré'};
const SB={new:'b-new',interested:'b-int',applied:'b-app',rejected:'b-rej'};
const SC={'Indeed':'b-indeed','LinkedIn':'b-linkedin','Google Jobs':'b-google',
  'Glassdoor':'b-glassdoor','HelloWork':'b-hw','La Bonne Alternance':'b-lba','France Travail (LBA)':'b-ft'};
let filter='all', allJobs=[], cfgOpen=true;
let keywords=[];

function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}

// ── Initialisation ──────────────────────────────────────────────────────────
async function init(){
  // Charger config depuis le serveur
  try{
    const cfg=await(await fetch('/api/config')).json();
    // Keywords
    keywords=[...cfg.keywords];
    renderTags();
    // Sites
    document.querySelectorAll('.site-cb').forEach(cb=>{
      cb.checked=cfg.jobspy_sites.includes(cb.value)||
        (cb.value==='lba'&&cfg.lba_available&&cfg.jobspy_sites.includes('lba'));
      if(cb.value==='lba'&&!cfg.lba_available){
        cb.parentElement.querySelector('label').title='Clé API LBA non configurée';
        cb.disabled=true;
      }
    });
    // Location
    document.getElementById('cfg-location').value=cfg.location||'Paris, France';
    document.getElementById('cfg-results').value=cfg.results_per_keyword||25;
    const distSel=document.getElementById('cfg-distance');
    const distStr=String(cfg.distance_km||25);
    [...distSel.options].forEach(o=>{if(o.value===distStr)o.selected=true;});
    // Hours
    const sel=document.getElementById('cfg-hours');
    const hoursStr=String(cfg.hours_old||720);
    [...sel.options].forEach(o=>{if(o.value===hoursStr)o.selected=true;});
    // Contract type
    if(cfg.contract_type){
      const cSel=document.getElementById('cfg-contract');
      [...cSel.options].forEach(o=>{if(o.value===cfg.contract_type)o.selected=true;});
    }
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
    span.innerHTML=esc(kw)+'<button onclick="removeTag('+i+')" tabindex="-1">×</button>';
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
  document.getElementById('cfg-panel').style.display=cfgOpen?'block':'none';
  document.getElementById('cfg-toggle-btn').textContent=cfgOpen?'⚙️ Masquer':'⚙️ Configurer';
}

// ── Lire la config du dashboard ──────────────────────────────────────────────
function getSearchParams(){
  const sites=[...document.querySelectorAll('.site-cb:checked')].map(cb=>cb.value);
  return{
    keywords:            keywords,
    jobspy_sites:        sites.filter(s=>!['lba','hellowork'].includes(s)),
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
    list.innerHTML='<div class="empty"><div class="empty-icon">🔍</div><p>Aucune offre ici.</p></div>';
    return;
  }
  list.innerHTML=jobs.map(j=>{
    const hasUrl=j.url&&j.url.startsWith('http');
    return`<div class="jc s-${j.status}">
  <div class="jt">
    <div><div class="jtitle">${esc(j.title)}</div><div class="jcomp">${esc(j.company||'—')}</div></div>
    <div style="display:flex;flex-direction:column;align-items:flex-end;gap:4px;flex-shrink:0">
      <span class="b ${SC[j.site]||'b-date'}">${esc(j.site||'')}</span>
      <span class="b ${SB[j.status]}">${SL[j.status]}</span>
    </div>
  </div>
  <div class="badges">
    ${j.contract_type?`<span class="b b-ct">${esc(j.contract_type)}</span>`:''}
    ${j.location?`<span class="b b-loc">📍 ${esc(j.location)}</span>`:''}
    ${j.salary?`<span class="b b-sal">💶 ${esc(j.salary)}</span>`:''}
    ${j.keyword?`<span class="b b-kw">${esc(j.keyword)}</span>`:''}
    ${j.posted?`<span class="b b-date">${esc(j.posted)}</span>`:''}
    <span class="b b-date">${esc(j.scan_date)}</span>
  </div>
  ${j.description?`<div class="jdesc">${esc(j.description)}</div>`:''}
  <div class="jactions">
    <button class="ab ${j.status==='interested'?'a-int':''}" onclick="setStatus(${j.id},'interested')">⭐ Intéressé·e</button>
    <button class="ab ${j.status==='applied'?'a-app':''}" onclick="setStatus(${j.id},'applied')">✅ Postulé·e</button>
    <button class="ab ${j.status==='rejected'?'a-rej':''}" onclick="setStatus(${j.id},'rejected')">✗ Ignorer</button>
    ${hasUrl?`<a href="${esc(j.url)}" target="_blank" class="jlink">Voir l'offre ↗</a>`:''}
  </div>
</div>`;}).join('');
}

async function setStatus(id,status){
  await fetch('/api/jobs/'+id+'/status',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({status})});
  toast({interested:'⭐ Intéressé·e',applied:'✅ Postulé·e',rejected:'✗ Ignoré'}[status]);
  load();
}
function filterBy(s){filter=s;load();}

async function runScraper(){
  if(keywords.length===0){toast('❌ Ajoute au moins un mot-clé');return;}
  const sites=[...document.querySelectorAll('.site-cb:checked')].map(cb=>cb.value);
  if(sites.length===0){toast('❌ Sélectionne au moins un site');return;}
  const btn=document.getElementById('scrape-btn');
  btn.disabled=true;
  document.getElementById('si').style.display='none';
  document.getElementById('sp').style.display='inline-block';
  document.getElementById('sl').textContent='Recherche en cours…';
  try{
    const params=getSearchParams();
    const d=await(await fetch('/api/scrape',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(params)
    })).json();
    showBanner(d.new_count>0?'ok':'warn',
      d.new_count>0?`✅ ${d.new_count} nouvelle(s) offre(s) trouvée(s)`:'ℹ️ Aucune nouvelle offre');
    load();
  }catch(e){showBanner('warn','❌ '+e.message);}
  finally{
    btn.disabled=false;
    document.getElementById('si').style.display='inline';
    document.getElementById('sp').style.display='none';
    document.getElementById('sl').textContent='Lancer la recherche';
  }
}

function showBanner(type,msg){
  const b=document.getElementById('banner');
  b.className='banner '+type;b.textContent=msg;b.style.display='flex';
  setTimeout(()=>b.style.display='none',6000);
}
function toast(msg){
  const t=document.getElementById('toast');
  t.textContent=msg;t.classList.add('show');
  setTimeout(()=>t.classList.remove('show'),2500);
}

// Autocomplete villes (API geo.api.gouv.fr, gratuite, sans clé)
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
  if(!e.target.closest('.autocomplete-wrap')) hideAc();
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
        "lba_available":       bool(CONFIG["lba_api_key"]),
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
        print(f"\n🚀  JobBot Dashboard → http://localhost:{args.port}")
        print(f"    Ctrl+C pour stopper\n")
        app.run(host="127.0.0.1", port=args.port, debug=False)
