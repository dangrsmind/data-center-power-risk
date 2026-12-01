"""Liminics national acquisition pilot. Public source queries only. No training labels."""
import csv, hashlib, json, pathlib, time, urllib.parse, urllib.request, datetime
OUT=pathlib.Path("acquisition-output"); OUT.mkdir(exist_ok=True)
REPORT=[]
TERMS=["DATA CENTER","DATA CENTRE","DATACENTER","DATA HALL","SERVER FARM"]
def read(url,params=None):
    if params: url+="?"+urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"Liminics public permit research/0.2","Accept":"application/json"}),timeout=45) as r:
        raw=r.read()
    obj=json.loads(raw)
    if isinstance(obj,dict) and (obj.get("error") or obj.get("code")): raise ValueError(str(obj)[:300])
    return obj,hashlib.sha256(raw).hexdigest()
def where(col): return "("+" OR ".join("upper("+col+") like '%"+term+"%'" for term in TERMS)+")"
def save(name,rows):
    (OUT/(name+".jsonl")).write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in rows))
def catalog():
    hits={}
    for q in ("building permits","commercial building permits","certificate of occupancy","building inspections"):
        for offset in range(0,5000,100):
            obj,_=read("https://api.us.socrata.com/api/catalog/v1",{"q":q,"limit":100,"offset":offset,"only":"datasets"})
            page=obj["results"]
            for hit in page:
                r=hit["resource"]; domain=hit.get("metadata",{}).get("domain","")
                hits[(domain,r.get("id"))]={"domain":domain,"dataset":r.get("id"),"name":r.get("name"),"url":hit.get("permalink"),"review":"jurisdiction, coverage, schema and license unaudited"}
            if len(page)<100:break
            time.sleep(.25)
        else: REPORT.append({"source":"catalog:"+q,"status":"page_cap_reached"})
    save("catalog_candidates",hits.values());return len(hits)
def collect_socrata(domain,dataset,description,name):
    base="https://"+domain
    meta,_=read(base+"/api/views/"+dataset+".json")
    cols={c["fieldName"] for c in meta["columns"]}
    if description not in cols:raise ValueError("description field unavailable")
    # Intentionally omit free-text descriptions, addresses, owners, applicants and contacts from public artifacts.
    safe={"permit_number","permit_","permitnum","permit_id","id","permit_type","permit_type_desc","permit_class","permit_class_mapped","work_class","work_class_mapped","permit_status","status","issued_date","issue_date","issueddate","issue_date_","applied_date","application_date","application_start_date","completed_date","completeddate","final_date","finalized_date","expiration_date","expired_date","original_zip","city","state","total_existing_bldg_sqft","total_new_add_sqft","square_feet","reported_cost","total_valuation","total_job_valuation"}
    fields=sorted(cols&safe)
    if not fields:raise ValueError("no approved fields")
    rows=[]; manifests=[]
    try:
        for offset in range(0,200000,1000):
            page,digest=read(base+"/resource/"+dataset+".json",{"$select":",".join(fields),"$where":where(description),"$order":":id","$limit":1000,"$offset":offset})
            if not isinstance(page,list):raise ValueError("unexpected response")
            rows.extend(page);manifests.append({"offset":offset,"response_sha256":digest,"rows":len(page)})
            if len(page)<1000:return len(rows)
            time.sleep(.25)
        raise RuntimeError("page cap reached")
    finally:
        save(name,rows);save(name+"_manifest",manifests)
def collect_loudoun():
    base="https://logis.loudoun.gov/gis/rest/services/LMARC/LandMARC_Permits/MapServer/1"
    meta,_=read(base,{"f":"json"});cols={c["name"] for c in meta["fields"]}
    fields=[x for x in ["ID","PermitNumber","CITY","STATE","PermitType","PermitWorkClass","PermitStatus","APPLYDATE","ISSUEDATE","FINALIZEDATE","SQUAREFEET","VALUE","DataSnapshot"] if x in cols]
    if not {"DESCRIPTION","ID","ISSUEDATE","FINALIZEDATE"}<=cols:raise ValueError("required fields missing")
    rows=[]; manifests=[];offset=0
    try:
        for _ in range(200):
            page,digest=read(base+"/query",{"f":"json","where":where("DESCRIPTION"),"outFields":",".join(fields),"returnGeometry":"false","orderByFields":"ID","resultOffset":offset,"resultRecordCount":1000})
            fs=page["features"];rows.extend(f["attributes"] for f in fs);manifests.append({"offset":offset,"response_sha256":digest,"rows":len(fs)})
            if not page.get("exceededTransferLimit") and len(fs)<1000:return len(rows)
            if not fs:raise RuntimeError("empty continuation page")
            offset+=len(fs);time.sleep(.25)
        raise RuntimeError("page cap reached")
    finally:save("va_loudoun",rows);save("va_loudoun_manifest",manifests)
def run(name,fn):
    try:REPORT.append({"source":name,"status":"query_completed_candidates_only","rows":fn()})
    except Exception as e:REPORT.append({"source":name,"status":"failed_or_partial","error":str(e)[:500]})
if __name__=="__main__":
    run("national_socrata_catalog",catalog)
    run("va_loudoun",collect_loudoun)
    run("tx_austin",lambda:collect_socrata("data.austintexas.gov","3syk-w9eu","description","tx_austin"))
    run("il_chicago",lambda:collect_socrata("data.cityofchicago.org","ydr8-5enu","work_description","il_chicago"))
    (OUT/"run_report.json").write_text(json.dumps({"utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"results":REPORT,"warning":"Candidate permits only; no verified phase matches, no outcome labels; Chicago excludes revoked/voided permits. Public artifact excludes free-text descriptions, precise addresses and contacts."},indent=2))
    print((OUT/"run_report.json").read_text())
