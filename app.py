import os, json, math, uuid
from datetime import datetime
from flask import Flask, render_template, request, jsonify, abort
from config import RATE_CARD, TARGET_UTILISATION, MIN_INSTANCES, SCALE_UP_DELAY_HOURS, HOURS_PER_MONTH, DAYS_PER_MONTH

app = Flask(__name__)

# Neon Postgres is the deployed database. SQLite is a local fallback for easy setup.
DATABASE_URL = os.getenv("DATABASE_URL", "")
def get_db():
    if DATABASE_URL:
        import psycopg
        return psycopg.connect(DATABASE_URL)
    import sqlite3
    conn = sqlite3.connect("cloudwise_local.db")
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    if DATABASE_URL:
        import psycopg
        with psycopg.connect(DATABASE_URL) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS scenarios (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, workload JSONB NOT NULL,
                result JSONB NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    else:
        import sqlite3
        with sqlite3.connect("cloudwise_local.db") as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS scenarios (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, workload TEXT NOT NULL,
                result TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
init_db()

TEMPLATES = {
 "college_erp": [15,12,10,8,7,10,25,50,75,90,85,70,65,60,70,85,95,80,60,45,35,25,20,16],
 "food_delivery": [10,8,6,5,5,8,20,40,55,60,50,45,40,50,65,80,95,100,90,75,55,35,20,12],
 "custom": [10]*24
}

def parse_workload(data):
    curve = data.get("traffic_curve", TEMPLATES.get(data.get("template","college_erp")))
    if isinstance(curve, str):
        curve = [int(x.strip()) for x in curve.split(",") if x.strip()]
    curve = [float(x) for x in curve]
    if len(curve) != 24 or any(x < 0 for x in curve):
        raise ValueError("Traffic curve must contain exactly 24 non-negative requests/second values.")
    users = int(data.get("users", 1))
    storage = float(data.get("storage_gb", 0))
    data_out = float(data.get("data_out_gb", 0))
    if users < 1 or storage < 0 or data_out < 0:
        raise ValueError("Users must be at least 1; storage and data-out cannot be negative.")
    return {"app_name": str(data.get("app_name","My workload"))[:100], "users":users,
            "traffic_curve":curve, "storage_gb":storage, "data_out_gb":data_out,
            "os_control":bool(data.get("os_control",False)),
            "data_must_stay_on_campus":bool(data.get("data_must_stay_on_campus",False))}

def recommend(w):
    # Transparent rules listed for the "How we decide" page.
    if w["os_control"]:
        service, reason = "IaaS", "OS-level control is required, so IaaS provides VM-level control."
    elif w["users"] >= 100 or max(w["traffic_curve"]) > 150:
        service, reason = "PaaS", "A managed PaaS is recommended for a workload needing convenient scaling."
    else:
        service, reason = "SaaS", "A small user-oriented workload can use a ready-made SaaS model."
    if w["data_must_stay_on_campus"]:
        deployment, deploy_reason = "Private", "Data must stay on campus, so private deployment is recommended."
    elif w["users"] > 300 or max(w["traffic_curve"]) > 250:
        deployment, deploy_reason = "Hybrid", "A high or variable workload can use hybrid deployment for flexibility."
    else:
        deployment, deploy_reason = "Public", "Public cloud is a flexible starting point without campus-only data constraints."
    return {"service_model":service,"service_reason":reason,
            "deployment_model":deployment,"deployment_reason":deploy_reason}

def instances_needed(rps, capacity):
    return max(MIN_INSTANCES, math.ceil(rps/(capacity*TARGET_UTILISATION)))

def scaling(w):
    curve=w["traffic_curve"]
    required=[instances_needed(r, RATE_CARD["paas"]["capacity_rps"]) for r in curve]
    # Scale-up requested now only becomes active in the next hour. Keep current capacity if demand is lower.
    actual=[MIN_INSTANCES]*24
    for h in range(1,24):
        actual[h]=max(required[h], actual[h-1] if required[h] > actual[h-1] else required[h])
    fixed=instances_needed(max(curve), RATE_CARD["paas"]["capacity_rps"])
    fixed_cost=fixed*RATE_CARD["paas"]["price_per_instance_hour"]*HOURS_PER_MONTH
    elastic_cost=sum(actual)*RATE_CARD["paas"]["price_per_instance_hour"]*30
    breaches=[h for h in range(24) if curve[h] > actual[h]*RATE_CARD["paas"]["capacity_rps"]*TARGET_UTILISATION]
    waste=max(0, (fixed*24-sum(required))/(fixed*24))*100
    return {"hours":[{"hour":h,"requests_per_second":curve[h],"needed_instances":required[h],"scaled_instances":actual[h]} for h in range(24)],
            "fixed_peak_instances":fixed,"overprovisioning_waste_percent":round(waste,2),
            "money_saved_vs_fixed":round(max(0,fixed_cost-elastic_cost),2),
            "sla_breach_hours":breaches,"fixed_24h_cost":round(fixed*6*24,2),
            "elastic_24h_cost":round(sum(actual)*6,2),
            "note":"Simulation uses 70% target utilisation, minimum 1 instance and 1-hour scale-up delay. No real instances are provisioned."}

def estimate(w):
    rec=recommend(w); peak=max(w["traffic_curve"])
    storage=round(w["storage_gb"]*RATE_CARD["storage_per_gb_month"],2)
    transfer=round(w["data_out_gb"]*RATE_CARD["data_out_per_gb"],2)
    # Choose smallest IaaS VM that can meet peak at 70% utilisation, else large VM count.
    vm_sizes=["small","medium","large"]
    chosen="large"
    for s in vm_sizes:
        if RATE_CARD["iaas"][s]["capacity_rps"]*TARGET_UTILISATION >= peak:
            chosen=s; break
    iaas_n=instances_needed(peak,RATE_CARD["iaas"][chosen]["capacity_rps"])
    iaas_compute=iaas_n*RATE_CARD["iaas"][chosen]["price_per_hour"]*HOURS_PER_MONTH
    reserved_compute=iaas_compute*(1-RATE_CARD["reserved_discount"])
    paas_n=instances_needed(peak,RATE_CARD["paas"]["capacity_rps"])
    paas_compute=paas_n*RATE_CARD["paas"]["price_per_instance_hour"]*HOURS_PER_MONTH
    saas_compute=w["users"]*RATE_CARD["saas"]["price_per_user_month"]
    onprem=RATE_CARD["on_premise"]["server_one_time"]/RATE_CARD["on_premise"]["amortisation_months"]+RATE_CARD["on_premise"]["power_upkeep_month"]
    onprem_n=instances_needed(peak,RATE_CARD["on_premise"]["server_capacity_rps"])
    onprem_compute=onprem*onprem_n
    options={
      "On-demand IaaS":{"compute":round(iaas_compute,2),"storage":storage,"transfer":transfer,"total":round(iaas_compute+storage+transfer,2),"detail":f"{iaas_n} × {chosen} VM(s)"},
      "Reserved IaaS":{"compute":round(reserved_compute,2),"storage":storage,"transfer":transfer,"total":round(reserved_compute+storage+transfer,2),"detail":f"{iaas_n} reserved {chosen} VM(s), 40% discount charged for 720 hours"},
      "PaaS":{"compute":round(paas_compute,2),"storage":storage,"transfer":transfer,"total":round(paas_compute+storage+transfer,2),"detail":f"{paas_n} app instance(s)"},
      "SaaS":{"compute":round(saas_compute,2),"storage":storage,"transfer":transfer,"total":round(saas_compute+storage+transfer,2),"detail":f"{w['users']} users × ₹150/user/month"},
      "On-premise":{"compute":round(onprem_compute,2),"storage":storage,"transfer":transfer,"total":round(onprem_compute+storage+transfer,2),"detail":f"{onprem_n} server(s); server cost amortised over 36 months plus ₹3,000 monthly upkeep"}
    }
    return {"recommendation":rec,"monthly_costs":options,"scaling":scaling(w),
            "rate_card_note":"Fictional ABES Cloud rate card; all costs simulated for 30 days (720 hours).",
            "workload":w}

@app.route("/")
def home(): return render_template("index.html")
@app.route("/how-we-decide")
def rules(): return render_template("rules.html")
@app.route("/health")
def health():
    return jsonify({"status":"ok","roll_no":os.getenv("ROLL_NO","SET_YOUR_ROLL_NO"),"problem":2,"commit":os.getenv("COMMIT_ID","local-dev")})
@app.route("/api/estimate",methods=["POST"])
def api_estimate():
    try: w=parse_workload(request.get_json(force=True)); return jsonify(estimate(w))
    except (ValueError,TypeError) as e: return jsonify({"error":str(e)}),400
@app.route("/api/scenarios",methods=["POST"])
def save_scenario():
    try:
        w=parse_workload(request.get_json(force=True)); result=estimate(w); sid=str(uuid.uuid4())[:8]
        if DATABASE_URL:
            import psycopg
            with psycopg.connect(DATABASE_URL) as conn:
                conn.execute("INSERT INTO scenarios(id,name,workload,result) VALUES(%s,%s,%s,%s)",(sid,w["app_name"],json.dumps(w),json.dumps(result)))
        else:
            import sqlite3
            with sqlite3.connect("cloudwise_local.db") as conn:
                conn.execute("INSERT INTO scenarios(id,name,workload,result) VALUES(?,?,?,?)",(sid,w["app_name"],json.dumps(w),json.dumps(result)))
        return jsonify({"id":sid,"share_url":f"/scenario/{sid}","result":result}),201
    except (ValueError,TypeError) as e: return jsonify({"error":str(e)}),400
@app.route("/scenario/<sid>")
def scenario(sid):
    if DATABASE_URL:
        import psycopg
        with psycopg.connect(DATABASE_URL) as conn:
            row=conn.execute("SELECT name,workload,result FROM scenarios WHERE id=%s",(sid,)).fetchone()
    else:
        import sqlite3
        with sqlite3.connect("cloudwise_local.db") as conn:
            row=conn.execute("SELECT name,workload,result FROM scenarios WHERE id=?",(sid,)).fetchone()
    if not row: abort(404)
    return render_template("scenario.html",name=row[0],workload=row[1],result=row[2])
@app.route("/api/scenarios/<sid>")
def get_scenario(sid):
    if DATABASE_URL:
        import psycopg
        with psycopg.connect(DATABASE_URL) as conn: row=conn.execute("SELECT workload,result FROM scenarios WHERE id=%s",(sid,)).fetchone()
    else:
        import sqlite3
        with sqlite3.connect("cloudwise_local.db") as conn: row=conn.execute("SELECT workload,result FROM scenarios WHERE id=?",(sid,)).fetchone()
    if not row: return jsonify({"error":"Scenario not found"}),404
    return jsonify({"workload":row[0],"result":row[1]})
@app.route("/api/compare",methods=["POST"])
def compare():
    ids=(request.get_json(silent=True) or {}).get("ids",[])
    if len(ids)!=2: return jsonify({"error":"Provide exactly two scenario IDs."}),400
    return jsonify({"scenarios":[get_scenario_data(x) for x in ids]})
def get_scenario_data(sid):
    if DATABASE_URL:
        import psycopg
        with psycopg.connect(DATABASE_URL) as conn: row=conn.execute("SELECT name,result FROM scenarios WHERE id=%s",(sid,)).fetchone()
    else:
        import sqlite3
        with sqlite3.connect("cloudwise_local.db") as conn: row=conn.execute("SELECT name,result FROM scenarios WHERE id=?",(sid,)).fetchone()
    if not row: return {"id":sid,"error":"Not found"}
    return {"id":sid,"name":row[0],"result":row[1]}
if __name__=="__main__": app.run(host="0.0.0.0",port=int(os.getenv("PORT",5000)))
