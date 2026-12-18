# Phase 3 • S1 delivery and reconciliation

Work from this directory. the original central plan sections 3.1–3.5. Keep synthetic and live environments separate.
- [x] Local durable dispatcher, per-farmer FIFO ordering, push adapter and gateway
- [x] Scoped worker tools and confirmed changes
- [x] Plan, task, ledger and reminder transactions
- [x] Pump failure demo, recovery, tests and operations

- [ ] External Gate 3 evidence from AWS, S2, S3 and a real device

## Checkpoint log

Initial inspection found no AWS CLI, default credentials file or AWS, SQS or VAPID environment settings. No infrastructure provisioned. No real subscription supplied. Test locally with independent sinks first.

A1 · Migration 004 and delivery.py. Three tests passed including botocore Stubber request validation, lease fencing, and simulated expired device. Isolated SSL keylog environment only in tests. boto3 and pywebpush locked with uv.

B1 and C1 · Added scoped REST operations, exact one-use approvals, synthetic catalogue and plan ledger. Tests passed for the two-socket Hindi confirmation prompt, denied premature edits, preserved water at version 6, replacement v4, replayed task completion and forbidden worker scope. Live plan broadcast still pending verification.

A2/B2/C2 · Two authenticated sockets received committed v4. Ten plan tests passed, including two concurrent publishers, decline/expiry/race, consumption, overlapping labour, incident closure, 52-message recovery and explicit notification acknowledgement. Added services.central.phase3 to exercise real loopback sockets.

D1 · Loopback run passed over HTTP and two real WebSockets. Full suite found an overly broad pending reminder key (35 passed, 1 failed). Migration 006 includes expected sequence and task in reminder uniqueness. The original failing test and readiness check passed on rerun.


D2 · Final local suite passed all 38 cases. The original loopback dashboard and new two-client HTTP/WebSocket run passed. See below for remaining integration gates.

## Run and verify

PowerShell in the central system directory using the environment from PHASE1.md. If restoring a checkout, use the locked uv sync command there. Use a standard Python invocation with assertions enabled.

~~~powershell
.\.venv\Scripts\python.exe -m services.central.phase3
.\.venv\Scripts\python.exe -m services.central.phase3 --serve
~~~

The first command seeds a fresh temporary PostgreSQL database, runs a real loopback Uvicorn server, exercises HTTP and two WebSockets and exits. The second repeats the test and keeps the result at http://127.0.0.1:8002/docs. Wait for PASS. Authorize using A from .local/phase3-tokens.json without quotes. GET /api/v1/dashboard should show HIGH and active plan version 4. GET /api/v1/farms/00000000-0000-4000-8000-000000000102/resources should show version 6, pump_available false and water_litres 8000. B sees an empty account. Ctrl+C closes the cluster. Restart for a clean run or after the one-hour session expires.

.local/phase3-report.json holds the last successful scenario. .local/phase3-deliveries.jsonl accumulates recorded external attempts across runs, including the earlier demo on port 8000. The earlier demo now also uses the durable dispatcher. Do not share .local, .env, .venv, database folders, subscription keys or tokens. The Phase 2 replay remains a separate scenario.

The clock begins at 18:00 IST on the fixture date and advances in real seconds. Pilot versions 1–3 are seeded with a fictional pump task and an advisory review to demonstrate removal of the pump task. This starts with two pending tasks, a variation from the abbreviated one-task dashboard example. The agent is scripted by phase3.py. The local Hindi turn, exact prompt, acceptance, repeated PATCH and plan PUT use the same server routes as S2 and S3. Expected FIFO sequence is FROST_DETECTED, USER_MESSAGE, USER_MESSAGE, RESOURCE_UPDATED. PLAN_UPDATED is a socket frame only.

## Where to resume

- db/migrations/versions/004 through 006 add approval records, consumption, attempts, worker receipt storage, farm threads and reminder uniqueness. Back up any persistent database before upgrades. Migrations run on startup and are forward only. For rollback use a compatible backup and matching code. Never reset shared data with tests.
- services/central/delivery.py uses 90-second fenced leases and records attempts before I/O. Reclaims preserve event and delivery IDs. A blocked FIFO head holds its farmer only. Push checks owner, consent, revision, explicit acknowledgement and subscription before sending. 404/410 retire the subscription, signing failures become BLOCKED, transient failures retry with backoff. Provider acceptance cannot prove device receipt. Upstream attempts can repeat after a crash.
- gateway.py owns the single live connection registry and separate channel jobs. A slow client is disconnected after a bounded send. Reconnect with a fresh ticket and restore dashboard, inbox and history. Worker replies are stored before forwarding. Transient status and chunks never advance message history. S2 should use the same message ID and sequence if a durable reply was already persisted.
- api.py and mutations.py define REST and frame validation. See contracts/openapi.json for request shapes, contracts/queue.json, callback.json, turn.json, plan-put.json and both confirmation schemas. OpenAPI responses are generic. Use fixtures, the v1 PDFs and tests/test_plans.py for examples. Worker tokens require a single operation, incident, farmer, issuer, worker audience and expiry. Keep worker tokens server-side. Only use the A or B tokens in the browser.
- resources.py checks accepted, unexpired, unused confirmation records against exact changed fields and versions. Initial resource setup outside an incident is silent. Later changes outside an incident use a farm thread and nullable incident context. Agree on this case with S2 before deployment.
- plans.py validates the fixed IDs and actions in fixtures/tasks.json. Finish time equals the deadline, start equals deadline minus trusted duration. The pilot checks cumulative water, money and electricity hours, worker and cover overlap, pump availability, prerequisites and incompatible tasks. Task completion charges the catalogue amounts once. No real treatments or actual metered usage are inferred. A newly invalid plan disappears from active_plan. Retain the latest stored version for optimistic writes even when superseded. Send an explicit replan request via chat if a task is infeasible.
- Follow-ups use NO_REPLY, CHECK_PROGRESS or TASK_REMINDER as pilot reasons. Align them with S2. The proposed v1 body has no task ID. Current reminders use conversation sequence to suppress stale work. S2 still needs to recheck relevance and record completed events when consuming SQS.


## Verification record · 18 December 2026

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short
.\.venv\Scripts\ruff.exe check services db fixtures tests
.\.venv\Scripts\ruff.exe format --check services db fixtures tests
.\.venv\Scripts\python.exe -m services.central.demo --smoke
~~~

38 passed in 31.47 seconds. Existing Starlette HTTPX TestClient deprecation warning remains. Ruff clean, 33 files formatted. Original demo returned Loopback dashboard OK. Phase 3 printed PASS. No server left running by these commands.

| Plan cases | Local evidence and gaps |
|---|---|
| C01–C06 | Real PostgreSQL registration, ownership, lease fencing, sharing, crash recovery, stale and invalid feeds. No real IMD or NDMA account. |
| C07–C10 | Replay duplicate suppression, rollback, FIFO failure, reclaim and another farmer progressing. No actual simultaneous S2 consumers or AWS outage. |
| C11–C12 | 52 messages over two history pages, reconnection, ACK replay, foreign access rejection, disconnected callback, 410 retirement, obsolete push suppression. Browser permission, closed-app delivery and click still untested. |
| C13–C16 | Two clients observed version 4. Changed approval, refusal, expiry, conflicting edit and stale task checks. Competing publications return 200 and 409. Water, labour, power, pump, cost and completed consumption checked. Closure rejects late proposals and cancels reminders. |
| C17–C19 | Invalid origins, ticket reuse, wrong scopes, receipt replay across gateway restart, abandoned dispatch lease. No live DLQ, expired hosted JWT, physical crash mid-send or real consumer replay test. |
| C20 | Phase 2 midnight and temporal evidence tests. |

## Operations and remaining Gate 3 work

The pilot uses local signing keys and HTTP on loopback. It runs synthetic cases only. The only executable configured for external sending is services.central.dispatcher. No resources were provisioned. Its default mode is a read-only report of delivery counts, age and attempts using S1_TEST_DATABASE_URL (SQLAlchemy postgresql+psycopg URL to a migrated isolated database). Explicit --send SQS, --send PUSH or --send both activates the selected transports for that database. Keep demo sinks separate. No real destination is configured in this workspace.

1. Arrange an isolated team database, HTTPS/WSS, trusted identity provider, per-client limits and shared configuration. GET /health/live checks the process. GET /health/ready checks migration 006. The simulation uses one gateway and no public administrative endpoints. Replace the local JWT issuer before hosting. The allowed browser origin defaults to http://localhost:5173.
2. Verify costs and permissions first. Set AWS_REGION and AGENT_QUEUE_URL for a test FIFO with a FIFO dead-letter queue. Use a send-only publisher identity. Check one real send with S2 and compare event IDs, group, sequence and redelivery receipts. S2 owns consumer deletion, visibility renewal and the DLQ exercise. No AWS account or queue access has been verified.
3. Configure VAPID_PRIVATE_KEY and VAPID_SUBJECT outside source control. Coordinate the matching public key with S3. The allowlist supports exact FCM, Mozilla and Apple push hosts. Test real subscriptions, permission denied, closed-app notification click, acknowledgement and unsubscribe. Record provider acceptance separately from device observation. Hindi simulation wording and English fallback still require human review.
4. Compare S2 and S3 against the exported files before enabling team writes. Replace synthetic catalogue assumptions with reviewed evidence, timing, power windows and unique task identities. The current catalogue is for one pilot farm. The synthetic clock and historical records do not establish live agricultural accuracy.
5. Monitor pending age, retries, BLOCKED subscriptions, stale provider timestamps, database health and DLQ depth. Keep credentials and raw message bodies out of logs. Review deployment, restore and device evidence before calling Gate 3 complete.
