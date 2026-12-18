# S1 Phase 2 handoff · 18 December 2026

Run commands from this directory. Follow the original central plan sections 2.1–2.4. Keep PHASE1.md for environment setup. Synthetic Jaipur risk replay and separate live weather check. No approved crop rules or authorised live bulletin credentials supplied.

- [x] A · Database migration, adaptive jobs, clock and lease recovery
- [x] B · Forecast normalization, source validation and bulletin imports
- [x] C · Regional and plot assessments, current dashboard and incident transactions
- [x] D · Agent-off replay, regression and recovery tests

## Checkpoint log


A passed on fresh PostgreSQL migration 002. Claim, renewal, expiry, late writer rejection and Retry-After tested. Lease times use the caller clock.

B passed. Tested provider request using HTTPX MockTransport, rejected invalid arrays and future data, suppressed a redistributed bulletin and applied cancellation. Manual imports require verified operator coverage and original issuer/reference. No live IMD or NDMA endpoints assumed.

C passed. Phase 1 suite passed after notification refactor. Phase 2 database test confirmed dashboard, one conversation, 0/1/1/2/3/4 events and no stale closure. Extended regression work follows.

D passed. PostgreSQL first-fetch failure exposed a psycopg negative-infinity timestamp conversion error. Limited the query to required columns and added migration 003 to use epoch for due reviews. Crop and monitoring updates now trigger local reviews. First live request failed with ConnectError. Retried with network access after backoff and verified real Open-Meteo data persisted on 18 December 2026 at 14:48:55 UTC. Current weather had all five fields. Risk stayed UNKNOWN as designed.

## Run from the central system directory in PowerShell

~~~powershell
.\.venv\Scripts\python.exe -m services.central.replay
.\.venv\Scripts\python.exe -m services.central.replay --serve-step 4
~~~

The first command runs all six checkpoints with no S2, AWS or network. It writes .local/phase2-report.json including regional summaries and plot assessments. The second stops at a chosen step 1–6 and runs the API at http://127.0.0.1:8001/docs until Ctrl+C. Use the A token from .local/replay-tokens.json for Swagger Authorize. B is empty. Tokens expire after an hour. Each run overwrites the report and uses a fresh temporary local PostgreSQL cluster. The ordinary Phase 1 demo still uses its own database on port 8000 for HTTP. Never share .local.

| Step | IST | Assessment | Incident | Cumulative notices and SQS rows each |
|---|---|---|---|---|
| 1 | 18:00 | LOW | None | 0 |
| 2 | 19:00 | HIGH | Open 1 | 1 |
| 3 | 19:15 | HIGH | Same 1 | 1 |
| 4 | 19:30 | CRITICAL | Open 2 | 2 |
| 5 | 21:30 | UNKNOWN | Open 3 | 3 |
| 6 | 21:45 | LOW | Closed 4 | 4 |

Window 02:00–06:00 IST on 19 December. One thread throughout. Event order FROST_DETECTED, FROST_ESCALATED, FORECAST_UPDATED, FROST_RESOLVED. Counts reflect committed work only. No external warning was sent.

## Live weather and verification

~~~powershell
.\.venv\Scripts\python.exe -m services.central.monitor --once
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check services db fixtures tests
~~~

The monitor uses a separate .local/weather cluster and fixed synthetic Jaipur point. A check before the due time returns the cached result. Omit --once to poll due work every minute until Ctrl+C. This process has no dispatcher or public API. Live weather and the simulated dashboard never mix. HTTPX moved to runtime dependencies. The existing Windows virtual environment and uv.lock are updated.

Final results were 13 passed (10 Phase 2 and 3 Phase 1), Ruff clean, loopback demo smoke passed and six report entries verified. One existing Starlette TestClient deprecation warning remains. Tests cover lease fencing and recovery, source errors and ordering, coverage, relay deduplication, cancellation, missing samples, shared forecast reuse, delayed farms, plot uncertainty, schedule changes, reminders, stale repeats, midnight, closure, new threats and paused API state. The paused API test uses TestClient in place of Uvicorn. No prolonged load or real device test.

## Source map and open boundaries

- db/migrations/versions/002_monitor.py and 003_review.py add source cursors, durable farm work, snapshots, bulletin history, reminders and change triggers. The runner migrates automatically.
- services/central/scheduler.py and monitor.py claim up to eight provider locations with two-minute leases. HTTP calls run in parallel outside transactions. Failed calls retry on subsequent ticks with jitter and backoff. Routine polling is hourly and active simulation polling is every 15 minutes. Freshness defaults to two hours. These are pilot choices. Each farm commits independently before due reminders are checked.
- weather.py validates GMT data and units. Manual import_bulletin accepts already verified records through a database transaction. See test_evidence for the exact shape. No automated IMD or NDMA integration, independently verified coverage or approved live crop rule set. Operator verification remains required. The code never infers frost from a district warning.
- risk.py and simulation.py use fictional hourly labels for Jaipur only. Missing stages stay unknown. The simulation uses LOW without gaps or active advisories for withdrawal. Never use these rules as real treatments. Operator summaries remain internal. Preparation deadline scheduling needs trusted task timings from S2.
- incidents.py, domain.py, api.py and models.py handle current reads independent of an open incident, historical versions, reminders, Hindi demo notifications and atomic outbox writes. contracts/queue.json was regenerated. Production consent fields and provider area mappings remain open. Real follow-up creation, plan validation, sender retries, S2 consumer checks and device delivery belong to Phase 3.
- Resume at central plan 3.1. Keep replay isolated, run the regression suite after each change and agree on structured task timing, evidence and confirmation fields with S2 before enabling edits.
