# CloudWise — Cloud Hackathon 2026 Problem 2

**Project overview:** CloudWise recommends cloud service and deployment models, compares simulated monthly costs, and demonstrates elasticity for a workload.

## System parameters (Problem Statement page 1)
Set in `config.py`:
- Target utilisation: 70% per instance
- Minimum instances: 1, at every hour
- Scale-up delay: 1 hour (new instance serves traffic next hour)
- Instance formula: ceiling(requests per second ÷ (capacity × target utilisation)), never below minimum

## Fictional ABES Cloud rate card
Also centralized in `config.py`: IaaS Small ₹4/hour (100 req/s, 2 vCPU, 4 GB), Medium ₹8/hour (200 req/s, 4 vCPU, 8 GB), Large ₹16/hour (400 req/s, 8 vCPU, 16 GB); reserved IaaS 40% off for 720 hours; PaaS ₹6/instance-hour (150 req/s); SaaS ₹150/user/month; on-prem server ₹2,40,000 over 36 months plus ₹3,000/month; storage ₹2/GB-month; data-out ₹5/GB.

## Technical architecture
Browser UI (HTML/CSS/JS) → Flask REST API on Render Free → Neon Postgres for saved scenarios. Local run falls back to SQLite. No important deployed data is held only in process memory or local disk. Cloud service model: Flask backend runs as PaaS; Neon is managed database/PaaS; the application offered to users is a SaaS-style advisor.

## Zero-cost proof
Use Render Free and Neon Free only. No credit/debit card entered; no paid plan started. Configure platform environment variables; do not commit secrets. Verify platform free-tier terms before deployment.

## Scaling to 800 users
The form supports 800+ users and a 24-hour requests-per-second traffic curve. The simulation estimates instances at 70% target utilisation, compares elastic count with fixed peak provisioning, estimates waste and cost savings, and flags SLA breach hours caused by the one-hour scale-up delay. If 800 users arrive simultaneously, the API/database free-tier capacity or application instance may be the first bottleneck; load testing is needed to identify the actual limit. A serverless or multi-instance deployment could add elasticity, but this starter project simulates it rather than provisioning real VMs.

## Setup and API
```bash
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```
Set `DATABASE_URL` to Neon Postgres for deployed saved scenarios. Without it, local SQLite is used.
- `GET /health`
- `POST /api/estimate` — workload JSON, returns recommendation, all cost options and scaling output
- `POST /api/scenarios` — saves estimate and returns share URL
- `GET /scenario/{id}` — shareable scenario page
- `GET /api/scenarios/{id}` — saved scenario JSON
- `POST /api/compare` — body `{"ids":["scenarioId1","scenarioId2"]}`

## Important links
Add live frontend URL, `/health` URL, public GitHub repo, and demo video URL after deployment.

## Declaration
This is an individual project. Declare AI assistance accurately in the submission form and explain the code yourself in the viva.
