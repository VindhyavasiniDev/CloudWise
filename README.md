# CloudWise — Cloud Hackathon Problem 2

CloudWise is a Flask learning project that recommends a service and deployment model, estimates monthly costs from the fictional ABES Cloud rate card, and simulates elasticity for a 24-hour workload.

**Requirements audit:** The official Problem 2 PDF was not present in this workspace. This implementation is audited against the requirements supplied with the task. Verify assumptions against the official PDF before submission.

## Features and architecture

Workload input includes user count, a predefined or custom 24-hour requests/second curve, storage, data out, OS control, and campus data restriction. The app explains recommendations, breaks down costs, simulates scaling, and saves, lists, shares, retrieves, and compares scenarios. Flask serves the HTML/CSS/JavaScript frontend. Local development uses SQLite; DATABASE_URL selects Neon PostgreSQL. Render hosts the Flask service. See [architecture.svg](architecture.svg).

## Recommendation rules

Educational heuristics: OS-level control selects IaaS. Otherwise 100 or more users or peak above 150 req/s selects PaaS; smaller user-oriented workloads suggest SaaS. Campus-only data selects private deployment. Otherwise over 300 users or peak above 250 req/s suggests hybrid; remaining workloads suggest public cloud. Check application, security, and compliance requirements before using a recommendation.

## Cost assumptions

Rates in config.py: IaaS Small ₹4/hour (100 req/s), Medium ₹8/hour (200 req/s), Large ₹16/hour (400 req/s); reserved IaaS discount 40% for 720 hours; PaaS ₹6/instance-hour (150 req/s); SaaS ₹150/user/month; on-prem ₹240,000/server amortized over 36 months plus ₹3,000/server/month (400 req/s); storage ₹2/GB-month; data-out ₹5/GB; month 720 hours.

Capacity formula: instances = max(1, ceil(peak requests/second ÷ (nominal capacity × 70%))). IaaS evaluates each VM size, computes count, and selects minimum hourly compute. Compute is billed for 720 hours. Reserved IaaS applies the 40% discount. On-prem compute is (₹240,000 ÷ 36 + ₹3,000) × servers. SaaS compute is users × ₹150. Storage and data-out are added to each option. Options represent different architectures and may not be equivalent; SaaS is a per-seat product estimate, not custom app hosting. Taxes, support, licensing, networking, and unlisted costs are excluded.

## Elasticity model

The 24-hour curve repeats for 30 days. Instances use 70% utilization and minimum one. Hour 0 starts at one. A scale-up requested from the prior hour becomes available in the following hour; downscaling is immediate. A breach occurs when traffic exceeds 70% of provisioned PaaS nominal capacity. Fixed peak uses the daily maximum for 720 hours; elastic cost multiplies daily instance-hours by 30. Waste compares unused fixed instance-hours with total fixed hours. Savings compares fixed and elastic monthly compute. No real infrastructure is provisioned or SLA modeled.

## Database

The app creates a scenarios table at startup: UUID id, name, workload JSON/JSONB, result JSON/JSONB, created_at. SQLite uses text JSON; PostgreSQL uses JSONB. SQL values are parameterized. SQLite is local and not durable across hosted restarts. If PostgreSQL is configured but unavailable, the app starts and scenario operations return generic 503 errors; see server logs. No sample records are inserted.

## API

| Method and path | Purpose |
| --- | --- |
| GET /health | Status, problem, roll number, commit |
| POST /api/estimate | Validate workload and return recommendations, costs, scaling |
| GET /api/scenarios?limit=50&offset=0 | List saved scenarios |
| POST /api/scenarios | Save and return ID, share URL, estimate |
| GET /scenario/<id> | Human-readable share page |
| GET /api/scenarios/<id> | Retrieve saved JSON |
| GET /api/compare?ids=<id1>&ids=<id2> | Compare two saved results |
| POST /api/compare | JSON form {"ids":["<id1>","<id2>"]} |

Estimate example fields: app_name, users, template, storage_gb, data_out_gb, os_control, data_must_stay_on_campus. For custom traffic, template is custom and traffic_curve must contain exactly 24 non-negative finite values. Invalid input returns JSON 400; unknown IDs return 404; database errors return 503. Health roll_no is null until ROLL_NO is set. Commit uses COMMIT_ID, Render's RENDER_GIT_COMMIT, then git rev-parse HEAD; it is unknown only if none is available.

## Setup and environment

Windows PowerShell:
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    $env:ROLL_NO = "your actual roll number"
    python app.py

Open http://127.0.0.1:5000. SQLite defaults to cloudwise_local.db; SQLITE_PATH overrides it. At startup, python-dotenv loads the project-root .env without overriding variables already set in the environment. Restart the app after changing .env. Run tests with: python -m unittest discover -s tests -v.

| Variable | Purpose |
| --- | --- |
| DATABASE_URL | Neon PostgreSQL URL for persistent scenarios |
| ROLL_NO | Your actual roll number; no placeholder is supplied |
| COMMIT_ID | Optional explicit commit identifier |
| SQLITE_PATH | Optional local SQLite file path |
| PORT | Render HTTP port; locally defaults to 5000 |

See .env.example.

## Neon and Render

1. Create a Neon project on the course-permitted free plan and keep its URL private.
2. Connect this repository to a Render Web Service on the permitted free plan.
3. Use build command pip install -r requirements.txt and start command gunicorn app:app. render.yaml includes /health check.
4. Set DATABASE_URL and your actual ROLL_NO in Render environment settings.
5. Deploy, verify /health, save a scenario, restart/redeploy, and retrieve it to verify persistence.
6. Check current free-tier terms and account eligibility. This workspace cannot verify them.

Neon schema is created at startup. A real connection cannot be tested without credentials. Deployment is not performed here.

## Tests, limitations, submission and viva

Tests use temporary SQLite and Flask's test client; they do not verify Neon, Render, or real provisioning. Anyone with a share link can see its scenario. Recommendations are heuristics and rates fictional.

Before submission, compare with the official PDF, configure actual ROLL_NO and Neon DATABASE_URL, deploy and verify public URL and health, add app/repository/demo links, and declare AI assistance accurately. Be ready to explain IaaS/PaaS/SaaS, public/private/hybrid, utilization and ceiling math, scale-up delay, breach hours, fixed versus elastic waste/savings, parameterized SQL/JSONB, and why hosted SQLite is not durable.

## Health response example

With no roll number configured, the response uses null rather than a made-up value. The commit value is read from configuration or the actual Git/Render commit:

    {"status":"ok","problem":2,"roll_no":null,"commit":"<actual commit identifier>"}

## Database initialization and health

When the Flask app imports, it calls init_db() and executes CREATE TABLE IF NOT EXISTS using the backend selected from DATABASE_URL. To initialize/check startup locally, set DATABASE_URL in the shell and run: python -c "import app; print(app.DATABASE_READY)". True means the schema setup command succeeded; the connection failure is logged without printing the connection string.

GET /health performs a read-only query against the scenarios table and returns database_backend (postgresql or sqlite) and database (available or unavailable). It returns HTTP 200 when the configured backend and scenarios table are reachable, or 503 with status degraded otherwise. It never includes the database URL, username, or password. PostgreSQL scenario operations use psycopg 3, JSONB adapters, dictionary rows, parameter placeholders, and a five-second connection timeout. With DATABASE_URL empty, the local SQLite file is used.
