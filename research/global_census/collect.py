"""Public-source census acquisition. Raw data is local only; stdout is aggregate."""
import argparse, csv, hashlib, io, json, sqlite3, urllib.request, unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ATLAS = "https://raw.githubusercontent.com/kiankyars/datacenter-atlas/main/verified_construction_core/2026-11-11-research-hundredfortieth/"
GLOBAL = "https://raw.githubusercontent.com/Ringmast4r/Global-Data-Center-Map/main/"
SOURCES = [
    ("global_inventory", GLOBAL+"datacenters.csv", "attribution_required_upstream_review", GLOBAL+"LICENSE"),
    ("atlas_sites", ATLAS+"sites.csv", "mixed_upstream_terms_hold", "https://github.com/kiankyars/datacenter-atlas/blob/main/DATA_LICENSE.md"),
    ("atlas_projects", ATLAS+"projects.csv", "mixed_upstream_terms_hold", "https://github.com/kiankyars/datacenter-atlas/blob/main/DATA_LICENSE.md"),
    ("atlas_evidence", ATLAS+"evidence.csv", "mixed_upstream_terms_hold", "https://github.com/kiankyars/datacenter-atlas/blob/main/DATA_LICENSE.md"),
]
def get(url):
    req=urllib.request.Request(url, headers={"User-Agent":"Open-source-census-research/1.0"})
    with urllib.request.urlopen(req,timeout=90) as response:
        raw=response.read(30_000_001)
    if len(raw)>30_000_000: raise ValueError("source exceeds byte limit")
    return raw

def norm(s):
    return " ".join(unicodedata.normalize("NFKC",s or "").casefold().split())

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--database",type=Path,help="Optional PRIVATE SQLite staging path; never commit or upload it")
    ap.add_argument("--report",type=Path)
    args=ap.parse_args()
    now=datetime.now(timezone.utc).isoformat()
    db=sqlite3.connect(args.database or ":memory:")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS snapshots(source TEXT, sha256 TEXT, url TEXT, fetched_at TEXT, rights_status TEXT, rights_url TEXT, row_count INTEGER, PRIMARY KEY(source,sha256));
    CREATE TABLE IF NOT EXISTS observations(source TEXT, sha256 TEXT, row_number INTEGER, payload TEXT, row_key TEXT, PRIMARY KEY(source,sha256,row_number), FOREIGN KEY(source,sha256) REFERENCES snapshots(source,sha256));
    """)
    db.execute("PRAGMA foreign_keys=ON")
    report={"retrieved_at":now,"sources":{},"production_imported":False,"unique_facility_count":None}
    try:
        manifest=json.loads(get(ATLAS+"manifest.json"))
    except Exception as exc:
        manifest=None
        report["atlas_manifest_error"]=type(exc).__name__
    for name,url,rights,rights_url in SOURCES:
        try:
            raw=get(url); digest=hashlib.sha256(raw).hexdigest()
            if name.startswith("atlas_"):
                if manifest is None: raise ValueError("manifest unavailable")
                expected=manifest["files"][url.rsplit("/",1)[-1]]["sha256"]
                if digest != expected: raise ValueError("manifest hash mismatch")
            try: decoded=raw.decode("utf-8-sig")
            except UnicodeDecodeError: decoded=raw.decode("cp1252")
            reader=csv.DictReader(io.StringIO(decoded,newline=""))
            rows=list(reader)
            if not reader.fieldnames or not rows or any(None in r or None in r.values() for r in rows):
                raise ValueError("malformed CSV")
            keys=[hashlib.sha256(json.dumps([norm(r[k]) for k in reader.fieldnames],ensure_ascii=False).encode()).hexdigest() for r in rows]
            with db:
                db.execute("INSERT OR IGNORE INTO snapshots VALUES (?,?,?,?,?,?,?)",(name,digest,url,now,rights,rights_url,len(rows)))
                db.executemany("INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?)",((name,digest,i,json.dumps(r,ensure_ascii=False),key) for i,(r,key) in enumerate(zip(rows,keys),1)))
            summary={"rows":len(rows),"distinct_normalized_rows":len(set(keys)),"sha256":digest,"rights_status":rights,"missing_by_field":{k:sum(not (r[k] or "").strip() for r in rows) for k in reader.fieldnames}}
            if name=="atlas_projects": summary["status_counts"]=dict(Counter(r["last_observed_physical_status"] for r in rows))
            if name=="atlas_sites": summary["country_code_count"]=len({r["country_iso_a2"] for r in rows if r["country_iso_a2"]})
            if name=="atlas_evidence": summary["license_counts"]=dict(Counter(r["license"] for r in rows))
            report["sources"][name]=summary
        except Exception as exc:
            report["sources"][name]={"error":type(exc).__name__,"message":str(exc)[:200]}
    report["sqlite_integrity"]=db.execute("PRAGMA integrity_check").fetchone()[0]
    report["foreign_key_violations"]=len(db.execute("PRAGMA foreign_key_check").fetchall())
    db.close()
    out=json.dumps(report,indent=2,ensure_ascii=False)
    if args.report: args.report.write_text(out,encoding="utf-8")
    print(out)
    return int(any("error" in s for s in report["sources"].values()) or report["sqlite_integrity"]!="ok" or report["foreign_key_violations"]!=0)
if __name__=="__main__":
    raise SystemExit(main())
