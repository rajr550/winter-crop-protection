# Integrating central, conversation and agricultural intelligence

The current main branch contains [Member 2 conversational worker](../agent), [Member 3 agricultural advisor](../agentic-intelligence/intelligence) and this central backend. The farmer UI is a separate client. Use Swagger or a scripted client until the UI is available.

**Verified locally** — the S1 pump replay passed. The existing worker Event validator accepted all four emitted queue bodies in sequence. No live three-service run, AWS delivery or device receipt has been verified.

## 1. Establish two working baselines

1. **Central owner** — follow the [S1 README](README.md). Run the phase3 command once, then use --serve to inspect the result. This scenario uses a scripted agent and records external sends.
2. **Worker and advisor owners** — in a separate terminal at the repository root, follow [the combined demo](../README.md) using the root Python 3.11 environment and requirements-integration.txt. Run the following after installing those dependencies.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --member3 --lang en
~~~

The combined demo supplies simulated central writes. Running both demos side by side does not connect them. Keep the two Python environments separate.

## 2. Verify the queue boundary before adding AWS

After a fresh Phase 3 run, execute this from the repository root using PowerShell. The log is append-only. This checks the last four SQS records, excluding push records.

~~~powershell
@"
import json
from pathlib import Path
from agent.contracts import Event
log = Path("central system/.local/phase3-deliveries.jsonl")
rows = [json.loads(line) for line in log.read_text(encoding="utf8").splitlines()]
events = [Event.model_validate(r["body"]) for r in rows if r["destination"] == "SQS"][-4:]
assert [e.event_type for e in events] == ["FROST_DETECTED", "USER_MESSAGE", "USER_MESSAGE", "RESOURCE_UPDATED"]
assert [e.sequence for e in events] == [1, 2, 3, 4]
print("Event format and ordering passed")
"@ | & '.\central system\.venv\Scripts\python.exe' -
~~~

These are completed replay records. Do not forward them into a live queue. They reference a disposable database.

## 3. Resolve the differences before connecting the worker

| Boundary | Current behaviour | Team action |
| --- | --- | --- |
| Service identity | S1 issues local-simulation tokens for s1-worker with subject worker and an explicit operation. [Agent tools](../agent/tools.py) sign crop-agent-v1 tokens for central with the farmer as subject and exact method and path. | Implement a separate worker verifier following [HANDOFF.md](../HANDOFF.md). Verify time, operation, farmer, farm, incident, conversation and persisted event context. For callbacks derive ownership from the conversation. Reject service credentials on farmer-only endpoints. |
| Conversation storage | S1 writes conversations, messages and confirmations. The worker expects the m2_ tables in [agent/schema.sql](../agent/schema.sql). Applying both schemas alone leaves independent histories. | Use a dedicated integration PostgreSQL database. Run S1 migrations through 006 and apply the worker schema. Agree on one sequence allocator. Adapt reserve, accept and history from [agent/store.py](../agent/store.py) for the S1 psycopg 3 transaction or implement an equivalent shared store. Reserve before emitting an event, store messages with the outbox, then ACK after commit. Avoid a second independent commit. |
| Confirmation | The worker can persist a prompt before calling S1. A disconnected client must still recover it and confirm exactly once. | Synchronize the approval record, full absolute change, version, expiry and message ID. Test a declined, expired and replayed approval. Verify S1 can authorize even when a callback arrives late. |
| Plan validation | S1 accepts only [synthetic tasks](fixtures/tasks.json) with fixed identifiers, names and requirements. The [worker examples](../examples/central-writes.json) include generated IDs, localized actions and structured evidence. | First share one trusted synthetic catalogue. Agree on stable task identity, duration, equipment, units, deadlines and references. Extend validation for reviewed evidence before accepting additional tasks. Keep unsupported actions rejected. |
| Follow-ups and lifecycle | The worker sends TASK_REMINDER for upcoming deadlines. S1 accepts this reason. The pilot uses a simulated clock. | Agree on the clock and schedule. Include the closed-incident status reply in integration testing. S1 currently rejects new durable chat turns on closed incidents. |
| Deployment | Demo servers bind to loopback and issue temporary keys. The agent requires HTTPS. | Provide a shared test endpoint with certificate verification, persistent isolated database, trusted worker configuration and allowed browser origin. Set CENTRAL_URL to the HTTPS origin without /api/v1. Never expose the development token issuer or copy local keys between laptops. |

## 4. Connect one path at a time

- **Central and worker first.** Start with an isolated synthetic event, a reserved conversation and a stored message. Use a test transport and a fixture advisor until the real advisor is ready. Check every response envelope and compare [central reads](../examples/central-reads.json) with [S1 OpenAPI](contracts/openapi.json). Require a UUID Idempotency-Key on public writes. Retry identical operations with the same key. Reload state on HTTP 409.
- **Worker and advisor.** Keep the existing signed HTTPS link. Follow the [advisor contract](../agentic-intelligence/shared/contracts/advisor-v1.md). Use /internal/v1/optimize for proposals and /internal/v1/guidance for information. S1 validates before publishing. The operational catalogue requires review.
- **Farmer client.** Authenticate, read GET /api/v1/dashboard, then POST /api/v1/ws-ticket. Connect within 30 seconds using /ws/v1?ticket=VALUE. On reconnect refresh the dashboard and paginate /api/v1/conversations/{id}/messages?after_seq=0. Deduplicate by message ID and sequence. Refresh on PLAN_UPDATED. Read the current dashboard before displaying an older stored plan.
- **External delivery last.** Use an isolated FIFO queue and FIFO dead-letter queue. Publish the stored body once with farmer_id as MessageGroupId and event_id as MessageDeduplicationId. Give the dispatcher send-only permissions and the worker separate consume permissions. Use a shared test database with one sender per configured channel. See [Phase 3 operations](PHASE3.md) for environment settings. Keep external sending disabled during local replay.

## 5. Acceptance run

- [ ] A severe incident creates one conversation, one inbox notice and independent push and FIFO work while the worker is stopped.
- [ ] Start the worker. Verify it reads that same conversation, gets a proposal from the advisor and delivers a Hindi reply through POST /internal/v1/deliveries.
- [ ] With two clients on account A, report a broken pump. Accept only pump_available=false. Expect 8,000 L unchanged, resource version 5 → 6 and plan version 3 → 4. Both clients see the update. Account B cannot access A.
- [ ] Retry the same message, approval and plan write. Confirm a single committed effect. Restart the worker and recover the conversation through history.
- [ ] Close the incident, suppress obsolete reminders and reject a late plan. Verify browser notification receipt and explicit acknowledgement separately.
- [ ] Record the commit, redacted event IDs, versions and actual device outcomes. Do not include credentials or farmer coordinates.

## Persistent weather polling

From the central system directory run `python -m services.central.live_monitor` in
the Central environment. Supply MONITOR_DATABASE_URL through the runtime secret
store with sslmode=verify-full and a trusted CA. Use a dedicated migrated database
containing only OPEN_METEO locations and at least one opted-in monitored farm.
Keep simulation writers disconnected. This process does not seed farms, change
providers, run migrations or start the delivery service.

The scheduler checks for due jobs every minute. Normal Open-Meteo refreshes are
hourly. Supervise this process separately from the API. The current risk rules
return UNKNOWN and NO_REVIEWED_RULE for live forecasts. Live frost warnings
require reviewed regional rules and an active event dispatcher.
