# Phase 1 • Central system and agentic intelligence

**Decision — offline integration passed. Network release remains blocked.** This is a laptop acceptance environment with real S1, S2A, S2B and PostgreSQL code, simulated weather, in-process WebSockets, TLS over memory buffers, Moto FIFO and deterministic command routing. No production accounts, farmer devices, real notifications, model calls or operational RAG. Do not proceed to field use. The network probe is separately reproducible and currently red.

## Resume here

- Workspace is D:\aws\Winter hacks\integrated-system. Local branch integration/phase-1 started at f7f54b9a34dcceb981dfb00bcd48b5270141c772. The working tree holds all changes. Origin push URL is DISABLED. No remote writes. The original code and planning folders remain separate.
- Plan is [BACKEND_INTEGRATION_PLAN.md](../integration/BACKEND_INTEGRATION_PLAN.md), sections 1.1 to 1.3. This file is the handoff. Keep the existing four phases.
- In Windows PowerShell, start in the new checkout. Use the supplied Python 3.12 environment. The runner sets working directories, creates temporary databases, generates fresh secrets, and closes the services after testing. No browser, Swagger session or pre-existing PostgreSQL server is required.

~~~powershell
Set-Location 'D:\aws\Winter hacks\integrated-system'
.\.venv\Scripts\python.exe -X utf8 verify_phase1.py --all
~~~

Expect joint 4 passed, agent 107 tests, central 38 passed and PASS offline only. A nonzero status or missing suite needs investigation. For a quick joint run omit --all. The equivalent PowerShell wrapper is .\check-phase1.ps1 -All. Run the independent network gate with the following command.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 verify_phase1.py --tcp
~~~

This repeats the joint checks and requires TCP success too. Currently the network part exits 1 with CERTIFICATE_VERIFY_FAILED. Do not suppress this error. To rebuild on a compatible Windows machine, create a Python 3.12 venv in .venv and install requirements-phase1.txt using uv pip install --python .venv/Scripts/python.exe -r requirements-phase1.txt. The separate upstream dependency files remain unchanged.

## Checkpoints

- [x] Separate full repository checkout, isolated joint environment and dependency freeze. No push.
- [x] Compared S1 routes, write models and fixtures, S2A signed tools, worker, event model and SQL, and S2B API and snapshot contracts. See the wire inventory and executable examples below.
- [x] S1 workers use a dedicated HS256 key, exact crop-agent-v1 issuer, central audience, integer iat and exp, maximum 60 seconds, method and path. Stored SQS body, session subject, farm, incident, conversation and route IDs must agree. Callback tokens bind the farmer and thread, plus the request must carry the delivery ID as its idempotency key. Farmer and demo worker credentials stay separate. Tests cover 401, 403, 404 and 409.
- [x] S2B uses a different key and advisor audience. Generated test root and leaf, SAN localhost and 127.0.0.1, per-client CA, startup wait, no system trust changes. Negative tests reject wrong CA and wrong hostname. The demo stops with a clear error if there is no plan.
- [x] Two advisor bridge cases now exercise TLS and HTTP/1.1 over paired OpenSSL memory BIOs and h11, with the ASGI app in-process. This replaces the socket for simulation_client by default. The explicit tcp=True path and --tcp probe retain Uvicorn and HTTPX sockets with verification enabled.
- [ ] TCP HTTPS sign-off. On this laptop the certificate received on loopback was issued by Norton Web/Mail Shield Untrusted Root instead of the ephemeral Integration test CA. Observed with localhost and IP SANs, trust_env=False and server startup confirmed. Both original bridge cases failed on TCP. Run the verified socket probe on a host with a trusted development endpoint and repeat the two bridge workflows over that transport before calling the network ready. Do not disable certificate checks, install an interception root or weaken endpoint protection.
- [x] Database cutover and role separation. S1 applies Alembic 001–006, then agent/schema.sql and services/central/shared.sql in one installation transaction for the shared portion. Version phase1-001 is checked by installer, readiness and worker. Fresh and populated S1 installs, repeat installation, ordered history and rollback after alert and turn creation were exercised.
- [x] Conversation trigger reserves the worker thread before incident commit. m2_threads.last_seq is authoritative. S1 accepts turns using agent.store.accept on its active psycopg cursor, saves confirmation decisions and enqueues before ACK. S1 messages is a read-only projection over m2_messages, next_seq mirrors last_seq + 1 for reminders. S1 history, callback, approval lookup and S2 history share the same durable records.
- [x] Restricted worker login has no direct farmer-table access, message insert or sequence update. append_worker validates the stored event and appends the worker frame within the receipt, memory and delivery transaction. Callback checks committed outbox and history. Status and chunks are transient. Closed threads admit one terminal FROST_RESOLVED reply only. Duplicate body, changed body, replay, foreign ownership, offline delivery and history after reconnect tested.
- [x] Two workers on separate PostgreSQL connections and one Moto FIFO. Paused A inside processing while B completed, with two sockets for A and one for B. Verified signed profile, farm, weather, risk, resources, incident, plan, Hindi turn, ACK and replies. Sequence 1 initial reply, 2 farmer, 3 Hindi reply, 4 offline resolution. B did not get A's frames. Component tests separately cover visibility heartbeat, failed processing without deletion, leased heads, backoff, retry and redelivery.
- [x] Real S1 simulation catalogue tested through worker-signed plan PUT and replay, task progress, follow-up, approval and resource PATCH. S2B guidance and optimization separately tested using its synthetic catalogue. No S2B-produced agricultural plan was installed in S1. The known proposal compatibility and provenance gap belongs to later phases.
- [x] pgvector 0.6.2 loaded in disposable evidence schema and returned the expected Euclidean distance for two test vectors. This checks the extension only.
- [ ] Bundled PostgreSQL reports ssl off. Use an isolated TLS-enabled database with verified hostname and CA for hosted evidence. This local cluster binds to loopback with SCRAM. No hosted database was configured.
- [ ] Operational rules.json is empty. Source reviewers, permission to use excerpts, valid interventions, approved embedding and generation models, region, quota and spend clearance are unconfirmed. No cloud calls. Phase 2 must demonstrate actual retrieval affecting decisions, including abstention. A vector query alone proves no grounding.

## Wire inventory and matching examples

Paths below use /api/v1 unless marked internal. F means authenticated farmer, W means scoped worker. IDs are canonical UUID strings. Counts and revisions are positive integers unless otherwise stated. Times are offset-aware ISO timestamps, compared in UTC and shown in IST. GET is read-only. S1 writes use an Idempotency-Key UUID per caller, method and route. Same request replays, changed payload conflicts. Success is HTTP 200 unless listed, with success true, data and null error. Invalid or expired credentials return 401, wrong scope 403, missing or hidden records 404, version or replay conflict 409, invalid body 422. Use the [S1 contract files](central%20system/contracts), [models](central%20system/services/central/models.py), [writes](central%20system/services/central/mutations.py), [agent tool adapter](agent/tools.py) and [advisor models](agentic-intelligence/intelligence/validation/models.py) for exact nested types. The [joint tests](central%20system/test_integration.py) inspect returned values. Examples use synthetic IDs with the last digits shown for readability.

| Route and caller | Request, returned data and example |
|---|---|
| GET farmers/me F W, PUT F | Profile may be null before setup. PUT name string, preferred_language hi/mr/en, location object. Profile 101 has farm 102. Worker sees its own farm only. |
| GET farms F, POST F, GET farms/{farm} F W | Array under items, create returns 201. Positive total_area_acres, optional location defaults to profile, nonempty plots with crop, area, stage and sowing date. Farm 102 has plots 103 and 104, 4 and 3 acres. Soil, boundary and variety may be null. |
| GET dashboard F | Optional farm_id. Weather, frost and active_plan may be null. See tests/test_plans.py under central system. |
| GET farms/{farm}/weather F W | Snapshot or null. Source SIMULATION, updated_at, stale flag, current.temperature_c 8.5 and hourly forecast when available. Old observations must not drive advice. |
| GET farms/{farm}/risk F W | Snapshot or null. HIGH FROST assessment 105, per-plot risks, expected start and end. |
| GET and PATCH farms/{farm}/resources F W | Farm, version, resources. Unknown values stay null. Omit unchanged fields. Known quantities use litres, integer workers, INR, hours, cover acres and boolean pump. Worker PATCH requires farmer_confirmed, exact confirmation_id and version. Example confirmed.json changes version 5 to 6 with pump false. |
| GET incidents/{incident} F W | Incident 106 binds farm 102, conversation 107, assessment, revision and OPEN or CLOSED status. |
| GET incidents/{incident}/plan F W, PUT W | Absent plan is null. PUT expected_version 0 for new or last version, resource_version, assessment_id, plan and tasks. Each task has UUID, priority, deadline, action, status, requirements, reason and references. Estimated cost may be null. Simulation version 3 to 4 replays once. |
| POST incidents/{incident}/followups W | Future due_at and NO_REPLY, CHECK_PROGRESS or TASK_REMINDER. Returns followup_id. Joint test schedules five minutes ahead. |
| PATCH tasks/{task} F | plan_version 4 and COMPLETED or INFEASIBLE. Test completion returns version 5. |
| GET conversations/{conversation}/messages F | after_seq defaults to 0. Up to 50 items, next_seq and has_more. Resume after 3 yields only 4. Worker reads its own history through PostgreSQL. |
| POST ws-ticket F and /ws/v1 | No body. One-use ticket, real expiration and origin check. USER_MESSAGE includes language, nonempty content, empty attachments and message_id. CONFIRMATION_RESPONSE uses confirmation_id and boolean accepted. ACK repeats original seq on retry. |
| POST and DELETE push/subscriptions F | POST endpoint and keys from subscription.json returns subscription_id. DELETE appends that UUID and returns it. No push sent. |
| GET notifications and POST notifications/{id}/ack F | Inbox items include nullable acknowledged_at. Empty JSON object acknowledges one owned notification and returns timestamp. |
| POST /internal/v1/deliveries W | delivery_id, farmer_id and typed frame. Matching durable seq and content required. Duplicate returns attempted 0 and failed 0. |
| POST /internal/v1/guidance and /internal/v1/optimize W to S2B | Mode guidance or plan, signed farm, language, plots, constraints, risk, weather, prior tasks and balances. Service derives operation ID from event, path and snapshot. See combined-request.json in agentic-intelligence/shared/mock_data. Both synthetic examples returned two tasks. Changed operation 409, wrong mode 422, evidence unavailable 503. |

FIFO uses farmer_id as group, event_id as deduplication UUID, schema 1.0, positive per-farmer sequence, aware timestamp and explicit nullable incident fields. The joint test feeds all seven S1 event shapes through agent.contracts.Event. FROST_DETECTED has revision, FROST_ESCALATED adds previous_severity, FORECAST_UPDATED has revision and new assessment_id, FROST_RESOLVED includes reason, USER_MESSAGE points at the stored text or decision, RESOURCE_UPDATED includes resource_version and changed_fields, FOLLOWUP_DUE includes followup_id and due_at. PLAN_UPDATED stays socket-only. First onboarding balances are quiet. Later non-incident updates use a real farm thread and authorize only profile and balance reads.

## Test record and recovery

- Initial component run reproduced the two bridge failures. An early joint run failed when the ticket test supplied text instead of bytes to HMAC. Corrected the fixture and reran. No credential values are recorded.
- 2026-12-19 05:20:50 UTC, Python 3.12.12, joint offline, expected zero exits. Actual joint 4/4 in 12.94 s, agent including isolated PostgreSQL 107/107 in 7.11 s, central 38/38 in 27.31 s. See .phase1-runs/20261219T052050825992Z.json for code and fixture hashes. No skipped PostgreSQL test.
- 05:21:51 UTC network check, joint 4/4 in 12.83 s, TCP failed in 1.28 s. See .phase1-runs/20261219T052151886437Z.json. Reports are ignored by Git and contain no raw tokens or chats. Each run writes a new file.
- Simulated IST clock crosses 23:59 on 18 December to 00:01 on 19 December 2026. The independent route exercise uses 18:00 IST. S1 API, S2A domain decisions and simulated S2B share the injected clock. JWT, certificate, ticket and lease time remain real. The aging forecast deliberately exercises the no-advice path. No live inference time or actual field calendar has been evaluated.
- Entry points are verify_phase1.py and check-phase1.ps1. S1 additions are integration.py and shared.sql next to api.py and domain.py. S2A changes are in contracts.py, engine.py, store.py and demo.py. S2B changes are in api.py, local_https.py and local_tls.py. The joint harness starts and stops the components in one process. Existing standalone demos are separate.
- Do not aim this installer at an existing personal cluster. It requires empty worker thread storage and checks backfilled message IDs, order, counts and ownership. Disposable clusters are reconstructed from fixtures. The original S1 messages table remains as phase1_archive during cutover. For a persistent rehearsal first stop publishers and consumers, take a full restorable snapshot including pending events and receipts and confirm both services use the same database. On failure restore the snapshot and matching service versions together. Never replay test messages into production.
- Next work is trusted network verification and a persistent TLS database rehearsal, then the evidence review and Phase 2 plan. Keep the RAG gate closed until a supported answer and an explicit abstention are traced to real retrieval.
