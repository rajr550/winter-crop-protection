# S1 handoff · 18 December 2026

Read the original central plan sections 1.1–1.4 and the v1.0 PDFs first. All paths relative to this folder. Synthetic data only.
- [x] Inspected workspace and contracts. No prior source. Windows Python 3.13 and uv present. Docker and PostgreSQL CLI absent from PATH.
- [x] Local environment and schema
- [x] Registry, auth and receipts
- [x] Incident, gateway and delivery recorders
- [x] Gate 1 tests and teammate artifacts

## Build log

Checkpoint A — uv.lock and Python 3.12 in .local/python. Verified PostgreSQL 16.2 loopback connection via bundled pgserver binaries with SCRAM. Initial Alembic migration and request models written. Expanded fixtures are included.

Checkpoint B — migration ran successfully (23 tables including Alembic). services/central/domain.py owns registration, HIGH transaction and shared sequence allocation. API and tests next.

Checkpoint C — api.py now has local auth, REST reads and writes, socket tickets, messages and scoped delivery callback. Untested until Gate 1.

Checkpoint D — first real PostgreSQL Gate 1 run passed, including simulated SQS outage. Refining subscription setup and exported contracts.


Checkpoint E — added device registration and removal, explicit notice acknowledgement, Swagger bearer authentication, concurrent registration and invalid-input checks. Corrected the malformed JSON test to send application/json. The initial HTTPX smoke client hit a Windows SSL keylog permission error. The loopback-only check now uses Python HTTPConnection. No system configuration changes.

Checkpoint F — moved implementation and local runtime into code. Original documents and diagram live in sibling planning. Run all commands from code.

## Resume here

The local Gate 1 slice passed. No service left running. Use PowerShell from the central system directory. Never share .local, .venv or .env. They include local credentials, database files and caches. Copy source, fixtures, contracts, project and lock files, tests, db and original plans together. No Git repository was present.

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m services.central.demo --smoke
.\.venv\Scripts\python.exe -m services.central.demo
~~~

The last command stays running on http://127.0.0.1:8000/docs until Ctrl+C. Run one instance only. The demo uses a persistent database under .local/demo and an ephemeral port for PostgreSQL. A fresh launch issues new one-hour tokens and invalidates the previous signing key. For a clean demo, stop the server and rename .local/demo and .local/phase3-deliveries.jsonl to unused backup names first. Tests use a separate temporary cluster under .local/tests. Early development runs left isolated stopped clusters there.

On a fresh Windows x64 checkout with uv installed, recreate dependencies first. The initial system Python 3.13 could not install pgserver. Use 3.12 as locked for this pilot.

~~~powershell
$env:UV_PYTHON_INSTALL_DIR = Join-Path $PWD '.local/python'
uv sync --native-tls --cache-dir .local/cache --python 3.12 --frozen
.\.venv\Scripts\ruff.exe check services tests db fixtures
~~~

The runner calls database.local_db then migrate, Alembic revision 001, seed, contract export and the recorder. Migration is forward only. Add new revisions for future changes. compose.yaml is optional scaffolding for a separate PostgreSQL 16 container. It is untested and the Windows runner uses bundled binaries directly.

## Integration handoff

Use contracts/openapi.json for implemented requests. Response schemas are generic, so use the v1.0 PDFs and fixtures for response fields. contracts/turn.json, callback.json and queue.json describe only the Gate 1 subset. Regeneration happens during tests or demo startup. The fixture inputs are included. The clock for auth, message times and outbox is real UTC. Weather and risk use the fixed 18 December 2026 IST simulation. No live advice.

S3 can use a second terminal while the server runs. The Swagger Authorize dialog accepts the token only. WebSocket and CORS expect http://localhost:5173. The sample below prints the dashboard without printing credentials.

~~~powershell
$tokens = Get-Content .local/tokens.json -Raw | ConvertFrom-Json
$headers = @{Authorization="Bearer $($tokens.A)"}
$base = 'http://127.0.0.1:8000/api/v1'
Invoke-RestMethod "$base/dashboard" -Headers $headers
$headers['Idempotency-Key'] = [guid]::NewGuid().ToString()
$ticket = (Invoke-RestMethod "$base/ws-ticket" -Method Post -Headers $headers).data.ticket
~~~

A is farmer 101, seeded farm 102, plots 103 and 104, assessment 105, incident 106 and conversation 107. B is empty farmer 201. Prefix numeric aliases with 00000000-0000-4000-8000- and pad the number to 12 digits. All writes under /api/v1 take a unique UUID Idempotency-Key per operation. Retry unchanged requests with their original key. Open ws://127.0.0.1:8000/ws/v1?ticket=VALUE within 30 seconds. Get a fresh ticket after use. Read tests/test_gate.py for executable Hindi message and callback examples.

S2 can inspect the simulation recorder at .local/phase3-deliveries.jsonl. It polls every second. Only SQS records carry queue envelopes. POST /internal/v1/deliveries uses the local worker token scoped to farmer 101, incident 106 and operation deliver. Use a new delivery_id, conversation 107 and the next gap-free seq. For this stub the gateway persists the final reply if absent, or recognises a prior matching message. Agree on the real worker persist-before-callback flow before integration. The current duplicate path suppresses live sends even for replies already persisted by S2. History is the recovery path. No tokens or personal data should be sent to teammates. Each machine can run its own copy.

## Verification on this machine

- [x] PostgreSQL 16.2 and Python 3.12.12. Fresh migration and reopening the persistent cluster succeeded.
- [x] pytest reported 3 passed. One Starlette TestClient deprecation warning about httpx. Tests exercise FastAPI with a real database, synthetic identities and no external services.
- [x] test_gate covers two plots, profile and farm receipts, 409 on changed retry, unknown resource balances, foreign reads, forced rollback with zero attempts, one Hindi notice, ticket reuse, two sockets, a repeated turn returning sequence 1, rejected changed turn, scoped reply at sequence 2, history and recorded FIFO recovery after push and socket proceeded independently.
- [x] test_registration_race_and_push checks identical concurrent farm requests and device ownership. test_bad_inputs checks malformed JSON, polygon validation and wrong socket origin.
- [x] Loopback Uvicorn smoke returned HIGH. Recorder captured SQS, PUSH and SOCKET. Those are simulated attempts only.

## Remaining boundaries and next work

- Only local JWT identities and loopback HTTP/WS. No hosted auth, cloud credentials, real SQS, live push, S2 planner or S3 browser integration. Never expose this runner publicly. Subscription URLs are stored for simulation only. Add provider validation before real dispatch.
- Only the controlled seeded farm opts into monitoring. Other locations are isolated by exact location snapshot until provider coverage and consent fields are agreed. No scheduler runs yet. The HIGH fixture uses fixed IDs and synthetic classifications. New resources start at version 1 with null balances and no plan. The later v5/v3 scenario is separate.
- Sockets deliver final worker replies. Risk socket outbox rows are recorded only. Synchronous database calls inside gateway paths, single-process connection routing and the recorder are pilot limitations. No production replay, leases or network retry guarantees. Agent tables and plan tables are initial scaffolding. Worker tool reads, confirmations, resource edits, plan and task writes and follow-ups remain future work.
- Next follow central plan 2.1. Add due-job leases, injected IST replay clock and consent checks. Then normalize forecast evidence, separate weather reads from open incidents, implement regional and plot rules with UNKNOWN handling, generalize open_high and test unchanged, escalation, stale and withdrawal with S2 stopped. Preserve all Gate 1 tests. Phase 3 owns real delivery and reconciliation.
