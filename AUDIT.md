# CloudWise requirements audit

The official Problem 2 PDF was not found in the workspace. The implementation is audited against the pasted task requirements and fictional rate card; formula fidelity to the official PDF still needs manual confirmation.

| Requirement | Status | Evidence / remaining work |
| --- | --- | --- |
| User count and 24-hour traffic templates | Complete | College ERP, food delivery, and custom curve are accepted; custom curve has 24-value validation. |
| Storage, data-out, OS control, campus-only input | Complete | Inputs are parsed, bounded, and passed to recommendations and cost calculations. |
| Service and deployment recommendations | Complete with heuristic | Explanations are returned and shown. Thresholds are documented; verify they match the assignment rubric. |
| Cost breakdown and fictional rate card | Implemented and tested | Compute, storage, transfer, and total are returned. PDF formula verification is outstanding. |
| Elasticity and breach calculation | Implemented and tested | 24 hours, 70% target, minimum one, one-hour scale-up delay, fixed/elastic comparison, waste, savings. Simulation assumptions documented. |
| Scenario save, list, share, retrieve, compare | Complete locally | SQLite endpoints and UI are tested. Cloud durability still needs Neon credentials and post-deploy restart verification. |
| REST API methods and HTTP status codes | Complete locally | Estimate, scenarios list/save/retrieve, GET and POST compare, health tested. |
| Health metadata | Complete except personal value | Problem and real commit returned; ROLL_NO intentionally null until the user sets it. |
| Local database persistence | Tested | Test inserts, reopens schema/connections, and retrieves saved scenario using a temporary SQLite database. |
| Neon PostgreSQL connection | Not tested | No DATABASE_URL credential provided. Set it in Render and verify persistence. |
| Safe input and error handling | Implemented and tested | Validation is JSON 400; missing IDs 404; database operation failures return generic 503; unexpected API errors return generic 500. |
| Deployment preparation | Files prepared | Procfile and render.yaml use Gunicorn and health check. Actual Render deployment and URL are not verified. |
| Production server start on this workstation | Not locally verifiable with Gunicorn | This is Windows; installed Gunicorn fails because it imports Unix-only fcntl. Render uses Linux. Flask development-server HTTP smoke test succeeded. |
| Architecture diagram | Complete | architecture.svg documents frontend, Flask components, deployment, and databases. |
| Official PDF comparison | Pending | PDF was not present in the workspace. |
| Personal roll number | Pending | Set ROLL_NO locally and in Render before submission. |
| Live deployment and cloud persistence | Pending | Requires account access, permitted free plan, and Neon credentials; not performed. |

## Manual submission actions

1. Compare thresholds, rates, instance formulas, and SLA definitions with the official PDF.
2. Add the actual roll number to ROLL_NO locally and in Render.
3. Add DATABASE_URL privately in Render and test scenario persistence after a redeploy.
4. Deploy the reviewed branch and verify the public application URL and /health response.
5. Add app, repository, and demo links to the submission.
6. Explain the assumptions and formulas in the viva; disclose AI assistance as required.

## Database health behavior

The health endpoint runs a read-only query against the scenarios table. It identifies only the selected backend and whether that schema is reachable; it does not return connection details. A database failure returns HTTP 503 with a degraded status. Module startup calls init_db() automatically; import app is the initialization command.
