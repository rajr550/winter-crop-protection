# Member 2 integration agreement

Use the supplied Communication Contracts v1.0 for external APIs. The database helper names, JWT details, structured evidence and Member 3 routes below are proposed internal conventions. Coordinate these with both teammates before live use.

## Member 1 · central system

Use one PostgreSQL database and the same schema search path across workers and the gateway. Apply [schema.sql](agent/schema.sql) before gateway startup. The worker also runs idempotent table creation on startup. Give the application a dedicated schema and limit privileges to this module. All tables are prefixed m2_. Use a normal psycopg2 cursor with tuple results.

1. Derive the farmer from the authenticated session. Check the farm, incident and conversation. Allocate the event ID and per-farmer outbox sequence on the server. Validate with `Event.model_validate(server_event)`.
2. Call `reserve(cursor, event)` in the transaction that creates the incident and conversation. Reserve non-incident conversations with a null incident. The worker rejects unreserved or mismatched conversations.
3. In the gateway use the following pattern for text and structured confirmation. The outbox function belongs to S1. Commit before sending the ACK.

~~~python
from agent.contracts import Event
from agent.store import accept, history, reserve

event = Event.model_validate(server_event)
with connection, connection.cursor() as cursor:
    saved, created = accept(cursor, event, browser_frame)
    if created:
        insert_s1_outbox(cursor, event.model_dump(mode="json"))
ack = dict(type="ACK", message_id=saved["message_id"],
           conversation_id=saved["conversation_id"], seq=saved["seq"], status="ACCEPTED")
~~~

4. Publish only committed events, in per-farmer sequence order. Use the stack's QueueUrl, MessageGroupId = farmer_id, MessageDeduplicationId = event_id and MessageBody = event.model_dump_json(). Preserve body and IDs on retry. [Example](examples/event.json) and [schema](examples/event.schema.json).
5. Use `history(cursor, server_context, after=0)` for reconnect pages. The context must supply server-verified farmer_id, farm_id, conversation_id and incident_id attributes. Internal callbacks are sent to POST /internal/v1/deliveries. Deduplicate by delivery_id. An offline device is a successful zero-recipient delivery. Clients recover from persisted history.
6. S1 publishes immediate inbox and push alerts independently. On closure S1 deactivates plans, cancels scheduled jobs and publishes FROST_RESOLVED. Member 2 deactivates its local follow-ups and posts the status once. An obsolete follow-up is ignored.

### Worker requests

Configure CENTRAL_URL as an HTTPS origin without /api/v1. Use the v1 success/error envelope on all endpoints including callbacks. Return the committed record on writes. Use 409 for stale versions, validate idempotency keys before version checks on retries, and reject the same key with a different body.

| Method | Path relative to /api/v1 |
| --- | --- |
| GET | /farmers/me |
| GET | /farms/{id}, /farms/{id}/weather, /farms/{id}/risk |
| GET, PATCH | /farms/{id}/resources |
| GET | /incidents/{id} |
| GET, PUT | /incidents/{id}/plan |
| POST | /incidents/{id}/followups |

[Read examples](examples/central-reads.json) show the data portion used by this worker. Incident status must be ACTIVE, OPEN, CLOSED or RESOLVED. Return null data for no plan. Keep the assessment ID stable on immaterial changes and advance it for a materially changed forecast. [Write examples](examples/central-writes.json) show the expected keys, bodies and outcomes. Follow-up responses include followup_id. Store the submitted due_at and publish that same timestamp with FOLLOWUP_DUE. Invalidate old jobs on replacement.

For a resource PATCH check the saved prompt against the authorised conversation, approved change, confirmation_id, resource_version and expiry. Validate the exact structured response recorded in m2_approvals and m2_messages. Consume once with a durable idempotency record. Do not reset omitted fields. A stale version requires new consent. For PUT plan reject closed incidents, stale resource or assessment IDs, altered completed work and invalid tasks. Publish the appropriate domain events after commit.

### Service tokens

Use separate random signing keys of at least 32 bytes for each service, kept out of source control. The worker sends a short-lived HS256 Bearer JWT with issuer crop-agent-v1, audience central or advisor, iat, exp (60 s), method and exact path. Enforce the algorithm, signature, issuer, audience, timestamps and matching method/path, then check ownership and permitted operations. Central calls carry sub = farmer_id, farm_id, conversation_id, incident_id and event_id. Delivery calls carry sub and conversation_id. Advisor requests carry sub = crop-agent-v1 and farm_id. Reject these tokens on normal farmer login routes. See [tools.py](agent/tools.py).

## Member 3 · agricultural intelligence

Set ADVISOR_URL to a separate HTTPS origin. Implement two idempotent POST routes with the same v1 response envelope. The worker passes a topic from general, timing, equipment, water, covers or priority. No raw chat, farmer name or coordinates are required.

| Route | Behaviour |
| --- | --- |
| /internal/v1/guidance | Return supported candidate tasks for a read-only explanation. No plan is published. |
| /internal/v1/optimize | Return feasible pending tasks, estimated_cost_inr and remaining_risks. |

Use the [request](examples/member3-request.json), [response](examples/member3-response.json) and [data schema](examples/proposal.schema.json). Use the requested language for action, reason and remaining risks. Keep stable UUIDs across revisions for unchanged tasks. Return only pending tasks. The worker carries completed and infeasible tasks forward. Match every reference to the exact action, district, state, crop and growth stage. Provide deadlines with explicit time offsets in the future and no later than expected_end. Omit unused resource fields. Keep the combined quantities of proposed tasks within available resources. Validate conflicts, sequencing and source suitability in the planner.

If no supported intervention exists, return success with null data. The worker reports uncertainty. The fixture's source label is for simulations only. Never copy a simulation into an operational knowledge base. With ADVISOR_URL unset, existing validated plans and conversation tools remain available but no new agricultural plan is generated.

## Joint smoke test

Regenerate examples before use. Start with an isolated test farmer, a reserved conversation and a simulated HIGH assessment. Check one response and one published plan. Send the same event again and check counts are unchanged. Submit the Hindi pump message, read the generated confirmation ID, then send a structured acceptance with a fresh message ID. Check that only pump_available changed and the new plan uses the latest resource version. Repeat after a competing resource edit and verify a fresh prompt. Close the incident during planning and verify no active plan is written. Record queue and CloudWatch evidence from the real deployment for the demo.
