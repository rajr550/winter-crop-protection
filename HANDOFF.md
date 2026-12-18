# Member 2 integration agreement

Use the supplied Communication Contracts v1.0 for external APIs. The database helper names, JWT details, structured evidence and Member 3 routes below are proposed internal conventions. Coordinate these with both teammates before live use.

## Member 1 · central system

The agent's internal `route_turn`, `write_reply` and `check_reply` calls do not require new public endpoints. Responses may contain a conversational summary followed by exact plan details, with newlines. Render the content as plain text and preserve the references array. Hinglish uses the existing hi wire code. The real gateway must send structured CONFIRMATION_RESPONSE messages. Text such as “yes” or “haan” is not proof of consent. The CLI converts these words for simulations only.

S1 owns continuous monitoring, dashboard data, risk detection and all event triggers. No polling of weather or independent detection runs inside this agent. Keep the seven original event names. Use FORECAST_UPDATED for material changes to temperature, onset, duration, precipitation or assessed plot priorities during an incident. Issue a new assessment_id and revision for every material change. The agent skips an unchanged current plan. Use FROST_ESCALATED for escalation and FROST_RESOLVED after deactivating the incident. Keep the original v1 incident lifecycle for the frost pilot.

Optional risk or weather fields `change_codes` and `hazards` may contain EARLIER_ONSET, TEMPERATURE_DROP, COLD_WAVE, EXTENDED_FROST, RAIN and HEAVY_RAIN. Use hazard_type on the risk assessment. Send cold wave and rainfall information in the current incident context. The agent passes S1's codes, start and end times, plot risk and weather to Member 3. It does not open standalone non-frost incidents.

The same CONFIRMATION_REQUEST may contain multiple absolute resource fields. Match the **entire** change to one saved approval. Apply all fields in a single PATCH transaction, increment the version once and emit one RESOURCE_UPDATED event. A refused or stale approval never authorises a partial write. Store application limits in the two additional agent tables via the updated schema. The resource record remains authoritative in S1. Feedback about a task is a constraint on replacement plans. The agent never marks a task completed or changes its status directly.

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

### Queue publisher for Member 1

For offline testing, run `python -m agent.aws_check` with the [development dependencies](requirements-dev.txt). It exercises [the publisher](agent/aws_runtime.py), worker and local reply gateway, including a duplicate event. The fake account and in-memory queue exist only inside the test process.

For an approved deployment, initialise one `live_session(allow_aws=...)` using the server operator's explicit startup flag. Configure AWS_DEFAULT_REGION and CROP_AWS_ACCOUNT_ID on the server. Call `connect_queue(session, queue_url, account_id)` once and reuse its binding. For each committed outbox entry call `publish_saved_event(binding, event)` and mark it sent only after a successful return. Keep failed entries for retry. Never derive the flag, queue URL, account or event IDs from a farmer message. The producer role needs sqs:GetQueueAttributes and sqs:SendMessage on the main queue. Member 2 only consumes.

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

The LLM tools `search_guidance` and `optimize_resources` are read-only. They use the existing guidance and optimise endpoints. Never publish, schedule or mutate farm records in response to an advisory calculation. Include reviewed references and the requested language for each action, with an explicit rationale for its priority. In Hinglish conversations the adviser receives hi, and the conversational summary can use Roman Hindi. Fresh guidance and preview data can be recalculated on retry.

The new [multi-plot request](examples/combined-request.json) and [options response](examples/combined-response.json) illustrate the additional fields. An individual proposal still works. A response may alternatively put one to twenty proposals inside `data.options`. The agent prefers more covered critical plots, then high and moderate plots, then a lower cost. Only distinct plots with pending actions count. The advisor ranks tasks within each proposal and supplies the reasons.

| Request field | Planner requirement |
| --- | --- |
| preview | Calculate with hypothetical availability. Never persist or trigger external actions in the planner. |
| constraints.finish_by | Every pending task must fit before the absolute deadline. |
| constraints.cost_below_inr | Return a strictly lower total cost. A saved budget also requires a known estimate, including zero for no-cost work. |
| constraints.exclude_equipment | List required equipment in each evidence reference's equipment array. Use an empty array when no equipment is needed. Missing declarations fail validation while an exclusion is active. Supported names include tractor, sprayer, heater, generator and irrigation_line. Pump availability is a separate resource. |
| constraints.excluded_tasks | Avoid previously rejected, failed, missed and infeasible actions on their original plots, including translations or paraphrases. |
| expired_task_ids | Replace overdue work with a new feasible action. Never recycle an expired task ID. |
| change_codes | Use the central assessment to reassess weather suitability. Do not infer weather from farmer messages. |

Constraints persist for this incident until replaced, cleared by `reset limits`, or closed. The reset command does not restore farm resources. A preview never replaces constraints. If no alternative qualifies, the agent withholds recommendations and requests clarification. S1 retains plan history. The planner must provide unique pending priorities for unambiguous feedback, stable task IDs, actual evidence, crop-stage suitability and detailed scheduling.

Set ADVISOR_URL to a separate HTTPS origin. Implement two idempotent POST routes with the same v1 response envelope. The worker passes a topic from general, timing, equipment, water, covers or priority. No raw chat, farmer name or coordinates are required.

| Route | Behaviour |
| --- | --- |
| /internal/v1/guidance | Return supported candidate tasks for a read-only explanation. No plan is published. |
| /internal/v1/optimize | Return feasible pending tasks, estimated_cost_inr and remaining_risks. |

Use the [request](examples/member3-request.json), [response](examples/member3-response.json) and [data schema](examples/proposal.schema.json). Use the requested language for action, reason and remaining risks. Keep stable UUIDs across revisions for unchanged tasks. Return only pending tasks. The worker carries completed and infeasible tasks forward. Match every reference to the exact action, district, state, crop and growth stage. Provide future deadlines with explicit time offsets no later than expected_start or an earlier finish_by limit. Omit unused resource fields. Keep the combined quantities of proposed tasks within available resources. Validate conflicts, sequencing and source suitability in the planner.

If no supported intervention exists, return success with null data. The worker reports uncertainty. The fixture's source label is for simulations only. Never copy a simulation into an operational knowledge base. With ADVISOR_URL unset, existing validated plans and conversation tools remain available but no new agricultural plan is generated.

## Joint smoke test

Regenerate examples before use. Start with an isolated test farmer, a reserved conversation and a simulated HIGH assessment. Check one response and one published plan. Send the same event again and check counts are unchanged. Submit the Hindi pump message, read the generated confirmation ID, then send a structured acceptance with a fresh message ID. Check that only pump_available changed and the new plan uses the latest resource version. Repeat after a competing resource edit and verify a fresh prompt. Close the incident during planning and verify no active plan is written. Record queue and CloudWatch evidence from the real deployment for the demo.
