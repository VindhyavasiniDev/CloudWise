"""CloudWise Flask application: transparent estimates and saved workload scenarios."""
import json
import logging
import math
import os
import sqlite3
import subprocess
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)

from flask import Flask, abort, jsonify, render_template, request, url_for
from werkzeug.exceptions import HTTPException
from config import (
    DAYS_PER_MONTH,
    HOURS_PER_MONTH,
    MIN_INSTANCES,
    RATE_CARD,
    SCALE_UP_DELAY_HOURS,
    TARGET_UTILISATION,
)

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_PATH = Path(os.getenv("SQLITE_PATH", str(ROOT / "cloudwise_local.db")))
MAX_USERS = 10_000_000
MAX_TRAFFIC_RPS = 10_000_000
MAX_STORAGE_GB = 10_000_000
MAX_DATA_OUT_GB = 10_000_000

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("cloudwise")

TEMPLATES = {
    "college_erp": [15, 12, 10, 8, 7, 10, 25, 50, 75, 90, 85, 70, 65, 60, 70, 85, 95, 80, 60, 45, 35, 25, 20, 16],
    "food_delivery": [10, 8, 6, 5, 5, 8, 20, 40, 55, 60, 50, 45, 40, 50, 65, 80, 95, 100, 90, 75, 55, 35, 20, 12],
    "custom": [10] * 24,
}


def _postgres_url():
    url = DATABASE_URL
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    parsed = urlparse(url)
    if parsed.hostname and parsed.hostname.endswith(".neon.tech") and "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def get_db():
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(_postgres_url(), connect_timeout=5, row_factory=dict_row)
    SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(SQLITE_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def database():
    conn = get_db()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    try:
        with database() as conn:
            if DATABASE_URL:
                conn.execute("""CREATE TABLE IF NOT EXISTS scenarios (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    workload JSONB NOT NULL,
                    result JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")
            else:
                conn.execute("""CREATE TABLE IF NOT EXISTS scenarios (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    workload TEXT NOT NULL,
                    result TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")
        return True
    except Exception:
        logger.error("Database schema initialization failed; check DATABASE_URL, connectivity, and schema permissions.")
        return False


DATABASE_READY = init_db()


def _number(value, label, *, minimum=0, maximum=None, integer=False):
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a number.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number.")
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite.")
    if integer and not number.is_integer():
        raise ValueError(f"{label} must be a whole number.")
    if number < minimum:
        raise ValueError(f"{label} must be at least {minimum}.")
    if maximum is not None and number > maximum:
        raise ValueError(f"{label} must be no more than {maximum}.")
    return int(number) if integer else number


def _boolean(value, label):
    if isinstance(value, bool):
        return value
    if value in (None, "", 0, "0", "false", "False", "off", "no"):
        return False
    if value in (1, "1", "true", "True", "on", "yes"):
        return True
    raise ValueError(f"{label} must be true or false.")


def parse_workload(data):
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object.")
    template = data.get("template", "college_erp")
    if not isinstance(template, str) or template not in TEMPLATES:
        raise ValueError("Choose a supported traffic template.")
    raw_curve = data.get("traffic_curve", TEMPLATES[template])
    if isinstance(raw_curve, str):
        raw_curve = raw_curve.split(",")
    if not isinstance(raw_curve, (list, tuple)) or len(raw_curve) != 24:
        raise ValueError("Traffic curve must contain exactly 24 requests/second values.")
    curve = [
        _number(value.strip() if isinstance(value, str) else value, f"Traffic value for hour {hour}",
                maximum=MAX_TRAFFIC_RPS)
        for hour, value in enumerate(raw_curve)
    ]

    raw_users = data.get("users", 1)
    users = _number(raw_users, "Users", minimum=1, maximum=MAX_USERS, integer=True)
    storage = _number(data.get("storage_gb", 0), "Storage (GB)", maximum=MAX_STORAGE_GB)
    data_out = _number(data.get("data_out_gb", 0), "Data out (GB)", maximum=MAX_DATA_OUT_GB)
    app_name = data.get("app_name", "My workload")
    if not isinstance(app_name, str) or not app_name.strip():
        raise ValueError("Application name must not be empty.")
    app_name = app_name.strip()
    if len(app_name) > 100:
        raise ValueError("Application name must be 100 characters or fewer.")

    return {
        "app_name": app_name,
        "users": users,
        "template": template,
        "traffic_curve": curve,
        "storage_gb": storage,
        "data_out_gb": data_out,
        "os_control": _boolean(data.get("os_control", False), "OS-level control"),
        "data_must_stay_on_campus": _boolean(
            data.get("data_must_stay_on_campus", False), "Campus data requirement"
        ),
    }


def recommend(workload):
    peak = max(workload["traffic_curve"])
    if workload["os_control"]:
        service = ("IaaS", "OS-level control is required, which needs virtual-machine access.")
    elif workload["users"] >= 100 or peak > RATE_CARD["paas"]["capacity_rps"]:
        service = ("PaaS", "The workload reaches the advisor's scale threshold; managed application hosting reduces server administration.")
    else:
        service = ("SaaS", "The workload is below the advisor's scale threshold and has no OS-control requirement; a ready-made per-user service is the simplest fit.")
    if workload["data_must_stay_on_campus"]:
        deployment = ("Private", "The workload requires data to remain on campus.")
    elif workload["users"] > 300 or peak > 250:
        deployment = ("Hybrid", "The user count or peak traffic is high; hybrid deployment is suggested for combining local and cloud capacity.")
    else:
        deployment = ("Public", "No campus-only data rule is set, and this workload fits the advisor's public-cloud starting point.")
    return {
        "service_model": service[0],
        "service_reason": service[1],
        "deployment_model": deployment[0],
        "deployment_reason": deployment[1],
        "rule_note": "These are transparent classroom heuristics. Confirm provider, compliance, and application requirements before deployment.",
    }


def instances_needed(requests_per_second, capacity):
    return max(MIN_INSTANCES, math.ceil(requests_per_second / (capacity * TARGET_UTILISATION)))


def scaling(workload):
    curve = workload["traffic_curve"]
    capacity = RATE_CARD["paas"]["capacity_rps"]
    required = [instances_needed(rps, capacity) for rps in curve]
    provisioned = []
    for hour, required_now in enumerate(required):
        if hour == 0:
            provisioned.append(MIN_INSTANCES)
        elif required_now <= provisioned[hour - 1]:
            # Downscales apply immediately.
            provisioned.append(max(MIN_INSTANCES, required_now))
        else:
            # Any scale-up requested from the previous hour's demand arrives now.
            delayed_scale = required[hour - SCALE_UP_DELAY_HOURS]
            provisioned.append(max(provisioned[hour - 1], delayed_scale, MIN_INSTANCES))

    fixed = max(required)
    fixed_instance_hours = fixed * 24
    elastic_instance_hours = sum(provisioned)
    unit_price = RATE_CARD["paas"]["price_per_instance_hour"]
    month_days = DAYS_PER_MONTH
    fixed_monthly_cost = fixed * unit_price * HOURS_PER_MONTH
    elastic_monthly_cost = elastic_instance_hours * unit_price * month_days
    savings = max(0, fixed_monthly_cost - elastic_monthly_cost)
    waste_percent = (fixed_instance_hours - sum(required)) / fixed_instance_hours * 100 if fixed_instance_hours else 0
    savings_percent = savings / fixed_monthly_cost * 100 if fixed_monthly_cost else 0
    breaches = [
        hour for hour, (rps, count) in enumerate(zip(curve, provisioned))
        if rps > count * capacity * TARGET_UTILISATION
    ]
    hours = [{
        "hour": hour,
        "requests_per_second": curve[hour],
        "needed_instances": required[hour],
        "scaled_instances": provisioned[hour],
    } for hour in range(24)]
    return {
        "hours": hours,
        "fixed_peak_instances": fixed,
        "fixed_instance_hours_per_day": fixed_instance_hours,
        "elastic_instance_hours_per_day": elastic_instance_hours,
        "overprovisioning_waste_percent": round(waste_percent, 2),
        "savings_percent": round(savings_percent, 2),
        "money_saved_vs_fixed": round(savings, 2),
        "fixed_monthly_cost": round(fixed_monthly_cost, 2),
        "elastic_monthly_cost": round(elastic_monthly_cost, 2),
        "sla_breach_hours": breaches,
        "assumptions": [
            "The traffic curve represents one repeated 24-hour day for a 30-day month.",
            "At the start of the day, only the minimum instance count is ready.",
            "A scale-up requested from one hour's demand is available in the next hour; scale-down is immediate.",
            "A breach hour is one where demand exceeds 70% of provisioned nominal capacity.",
        ],
        "note": "This simulator estimates capacity; it does not provision real cloud instances.",
    }


def _monthly_option(compute, storage, transfer, detail):
    return {
        "compute": round(compute, 2),
        "storage": round(storage, 2),
        "transfer": round(transfer, 2),
        "total": round(compute + storage + transfer, 2),
        "detail": detail,
    }


def estimate(workload):
    peak = max(workload["traffic_curve"])
    storage = workload["storage_gb"] * RATE_CARD["storage_per_gb_month"]
    transfer = workload["data_out_gb"] * RATE_CARD["data_out_per_gb"]

    # One VM size is selected and then replicated as needed; each VM is billed for 720 hours.
    iaas_candidates = []
    for size in ("small", "medium", "large"):
        candidate = RATE_CARD["iaas"][size]
        count = instances_needed(peak, candidate["capacity_rps"])
        iaas_candidates.append((count * candidate["price_per_hour"], size, count))
    _, chosen, iaas_count = min(iaas_candidates)
    iaas = RATE_CARD["iaas"][chosen]
    iaas_compute = iaas_count * iaas["price_per_hour"] * HOURS_PER_MONTH
    reserved_compute = iaas_compute * (1 - RATE_CARD["reserved_discount"])

    paas_count = instances_needed(peak, RATE_CARD["paas"]["capacity_rps"])
    paas_compute = paas_count * RATE_CARD["paas"]["price_per_instance_hour"] * HOURS_PER_MONTH
    saas_compute = workload["users"] * RATE_CARD["saas"]["price_per_user_month"]

    onprem = RATE_CARD["on_premise"]
    onprem_count = instances_needed(peak, onprem["server_capacity_rps"])
    per_server_monthly = onprem["server_one_time"] / onprem["amortisation_months"] + onprem["power_upkeep_month"]
    onprem_compute = onprem_count * per_server_monthly

    options = {
        "On-demand IaaS": _monthly_option(iaas_compute, storage, transfer, f"{iaas_count} {chosen} VM(s), billed for 720 hours"),
        "Reserved IaaS": _monthly_option(reserved_compute, storage, transfer, f"{iaas_count} reserved {chosen} VM(s), 40% discount for 720 hours"),
        "PaaS": _monthly_option(paas_compute, storage, transfer, f"{paas_count} app instance(s), billed for 720 hours"),
        "SaaS": _monthly_option(saas_compute, storage, transfer, f"{workload['users']} users × ₹150 per user/month; per-seat service, not custom app hosting"),
        "On-premise": _monthly_option(onprem_compute, storage, transfer, f"{onprem_count} server(s); ₹240,000 amortized over 36 months plus ₹3,000 upkeep per server/month"),
    }
    return {
        "recommendation": recommend(workload),
        "monthly_costs": options,
        "cost_assumptions": [
            "The 24-hour traffic curve is used to provision each option for peak demand, then compute is billed for 720 hours.",
            "Storage and data-out use the supplied rate card and are added to every option; SaaS and on-premise comparisons are illustrative and may not be equivalent to hosting a custom application.",
            "Reserved IaaS assumes all 720 monthly hours qualify for the 40% discount.",
            "The selected IaaS VM size is the smallest single size that meets peak demand at 70% target utilization; additional VMs of that size are added as required.",
            "Taxes, support, software licenses, networking, and provider-specific charges are excluded.",
        ],
        "scaling": scaling(workload),
        "rate_card_note": "Fictional ABES Cloud rates; monthly estimates use 30 days and 720 hours.",
        "workload": workload,
    }


def _request_json():
    if not request.is_json:
        raise ValueError("Send a JSON request body with Content-Type: application/json.")
    data = request.get_json(silent=True)
    if data is None:
        raise ValueError("Request body must contain valid JSON.")
    return data


def _db_error_response(error):
    logger.error("Scenario database operation failed (%s); check DATABASE_URL and database availability.", type(error).__name__)
    return jsonify({"error": "Scenario storage is temporarily unavailable. Check the database configuration and try again."}), 503


def database_status():
    """Return a credential-safe connectivity result for the configured database."""
    try:
        with database() as conn:
            conn.execute("SELECT 1 FROM scenarios LIMIT 1").fetchone()
        return "available"
    except Exception as error:
        logger.warning("Database health check failed (%s).", type(error).__name__)
        return "unavailable"


def _decode_json(value):
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def _scenario_values(row):
    if not row:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    return dict(row)


def _get_scenario(sid):
    with database() as conn:
        row = conn.execute(
            "SELECT id, name, workload, result, created_at FROM scenarios WHERE id = %s" if DATABASE_URL
            else "SELECT id, name, workload, result, created_at FROM scenarios WHERE id = ?",
            (sid,),
        ).fetchone()
    return _scenario_values(row)


def _insert_scenario(sid, workload, result):
    with database() as conn:
        if DATABASE_URL:
            from psycopg.types.json import Jsonb
            conn.execute(
                "INSERT INTO scenarios (id, name, workload, result) VALUES (%s, %s, %s, %s)",
                (sid, workload["app_name"], Jsonb(workload), Jsonb(result)),
            )
        else:
            conn.execute(
                "INSERT INTO scenarios (id, name, workload, result) VALUES (?, ?, ?, ?)",
                (sid, workload["app_name"], json.dumps(workload), json.dumps(result)),
            )


@app.get("/")
def home():
    return render_template(
        "index.html",
        rate_card=RATE_CARD,
        target_utilisation=TARGET_UTILISATION,
        min_instances=MIN_INSTANCES,
        hours_per_month=HOURS_PER_MONTH,
    )


@app.get("/how-we-decide")
def rules():
    return render_template("rules.html")


def _git_commit():
    configured = os.getenv("COMMIT_ID", "").strip()
    if configured:
        return configured
    render_commit = os.getenv("RENDER_GIT_COMMIT", "").strip()
    if render_commit:
        return render_commit
    try:
        return subprocess.check_output(
            ["git", "-c", f"safe.directory={ROOT}", "rev-parse", "HEAD"],
            cwd=ROOT, stderr=subprocess.DEVNULL, text=True, timeout=2
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


@app.get("/health")
def health():
    db_status = database_status()
    response = jsonify({
        "status": "ok" if db_status == "available" else "degraded",
        "problem": 2,
        "roll_no": os.getenv("ROLL_NO", "").strip() or None,
        "commit": _git_commit(),
        "database_backend": "postgresql" if DATABASE_URL else "sqlite",
        "database": db_status,
    })
    return response, 200 if db_status == "available" else 503


@app.post("/api/estimate")
def api_estimate():
    try:
        return jsonify(estimate(parse_workload(_request_json())))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


@app.get("/api/scenarios")
def list_scenarios():
    try:
        limit = _number(request.args.get("limit", 50), "Limit", minimum=1, maximum=100, integer=True)
        offset = _number(request.args.get("offset", 0), "Offset", maximum=1_000_000, integer=True)
        with database() as conn:
            query = (
                "SELECT id, name, created_at FROM scenarios ORDER BY created_at DESC LIMIT %s OFFSET %s"
                if DATABASE_URL else
                "SELECT id, name, created_at FROM scenarios ORDER BY created_at DESC LIMIT ? OFFSET ?"
            )
            rows = conn.execute(query, (limit, offset)).fetchall()
        return jsonify({"scenarios": [dict(row) for row in rows], "limit": limit, "offset": offset})
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        return _db_error_response(error)


@app.post("/api/scenarios")
def save_scenario():
    try:
        workload = parse_workload(_request_json())
        result = estimate(workload)
        sid = str(uuid.uuid4())
        _insert_scenario(sid, workload, result)
        return jsonify({
            "id": sid,
            "share_url": url_for("scenario", sid=sid),
            "api_url": url_for("get_scenario", sid=sid),
            "result": result,
        }), 201
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except Exception as error:
        return _db_error_response(error)


@app.get("/scenario/<sid>")
def scenario(sid):
    try:
        row = _get_scenario(sid)
    except Exception as error:
        return _db_error_response(error)
    if not row:
        abort(404)
    workload_data = _decode_json(row["workload"])
    result_data = _decode_json(row["result"])
    return render_template(
        "scenario.html",
        name=row["name"],
        workload_data=workload_data,
        result_data=result_data,
        workload=json.dumps(workload_data, indent=2, ensure_ascii=False),
        result=json.dumps(result_data, indent=2, ensure_ascii=False),
    )


@app.get("/api/scenarios/<sid>")
def get_scenario(sid):
    try:
        row = _get_scenario(sid)
    except Exception as error:
        return _db_error_response(error)
    if not row:
        return jsonify({"error": "Scenario not found."}), 404
    return jsonify({
        "id": row["id"],
        "name": row["name"],
        "workload": _decode_json(row["workload"]),
        "result": _decode_json(row["result"]),
        "created_at": row["created_at"],
    })


def _compare(ids):
    if not isinstance(ids, list) or len(ids) != 2 or any(not isinstance(value, str) or not value for value in ids):
        return jsonify({"error": "Provide exactly two scenario IDs."}), 400
    try:
        compared = []
        for sid in ids:
            row = _get_scenario(sid)
            if not row:
                return jsonify({"error": f"Scenario {sid} was not found."}), 404
            compared.append({
                "id": row["id"], "name": row["name"], "result": _decode_json(row["result"])
            })
        return jsonify({"scenarios": compared})
    except Exception as error:
        return _db_error_response(error)


@app.get("/api/compare")
def compare_get():
    ids = request.args.getlist("ids")
    if len(ids) == 1 and "," in ids[0]:
        ids = ids[0].split(",")
    return _compare(ids)


@app.post("/api/compare")
def compare_post():
    try:
        data = _request_json()
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return _compare(data.get("ids") if isinstance(data, dict) else None)


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found."}), 404
    return render_template("404.html"), 404


@app.errorhandler(413)
def request_too_large(error):
    return jsonify({"error": "Request body is too large; send at most 64 KB."}), 413


@app.errorhandler(Exception)
def unhandled_exception(error):
    if isinstance(error, HTTPException):
        return error
    logger.exception("Unhandled application error")
    if request.path.startswith("/api/"):
        return jsonify({"error": "An unexpected server error occurred."}), 500
    return render_template("500.html"), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
