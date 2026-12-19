# Winter Crop Protection System
## Three-service integration plan

[Team repository](https://github.com/rajr550/winter-crop-protection) · [Reviewed version f7f54b9](https://github.com/rajr550/winter-crop-protection/commit/f7f54b9) · Planning document

**First milestone.** Run one synthetic frost incident through all three services on a laptop. A farmer should receive an immediate alert, see a proposed plan, confirm a resource change and receive one revised plan. Use a scripted client until the frontend is ready.

| Member | Owns | First deliverable |
|---|---|---|
| 1 · Atharva | Central backend, monitoring, farm records, notifications | Accept authenticated worker requests and publish committed events |
| 2 · Conversation agent | Event handling, Bedrock, tool calls, conversation memory, approvals | Process one central event using the shared conversation and return a reply |
| 3 · Shiv | Agricultural evidence, retrieval, optimization, alternatives | Return a feasible, evidence-backed proposal that central can validate |

## What works today

- **Member 1** passed 38 local tests. Two WebSocket clients received the simulated pump update. Member 2’s parser accepted all four recorded events in order.
- **Members 2 and 3** passed 107 tests together. Their signed HTTPS demo used the actual advisor service with simulated farm records and evidence.
- **AWS** SQS and Bedrock each passed a separate live trial. The three services have yet to run together against a shared database and live queue.
- **Field readiness** The operational catalogue contains zero approved actions. Keep recommendations labelled as simulations until qualified reviewers approve applicable evidence.

## Target architecture

```mermaid
flowchart TD
    Weather[Weather APIs and scheduler] --> Central[1 · Central monitoring and API]
    Central -->|Immediate warning| Gateway[1 · Inbox, WebSocket and push]
    Central -->|Committed events| Queue[Amazon SQS FIFO]
    Queue --> Agent[2 · Conversation worker]
    Agent <-->|Interpret messages and explain results| Model[Amazon Bedrock]
    Agent <-->|Read context and request approved writes| Central
    Agent <-->|Guidance and optimization over HTTPS| Advisor[3 · Agricultural advisor]
    Advisor --> Evidence[Reviewed evidence and resource constraints]
    Agent -->|Saved reply| Gateway
    Central <--> DB[(PostgreSQL)]
    Agent <-->|Memory, receipts and delivery outbox| DB
    Gateway --> Farmer[Farmer or test client]
    Farmer -->|Message or structured confirmation| Central
```

The central system sends critical alerts independently of the agent. A model outage must never delay the first warning. Member 3 proposes options, Member 2 validates and selects an option, and Member 1 rechecks the latest records before committing it.

## Work by member

### Member 1 · Central system

- [ ] Add a verifier for Member 2’s service tokens alongside the existing pilot authentication. Check ownership against stored records. Keep service tokens off farmer-only routes.
- [ ] Agree with Member 2 on one conversation history and one message sequence allocator. Save each incoming message and its outgoing event in one database transaction. Acknowledge the client after commit.
- [ ] Publish events from the outbox in per-farmer order. Retry with the original event ID and body. Keep critical inbox and push delivery independent.
- [ ] Verify the authenticated approval, exact requested changes, confirmation ID, resource version and expiry. Apply an accepted change once, preserve omitted fields and emit one resource update.
- [ ] Replace the fixed task allowlist with validation against a shared, trusted catalogue. Check plot ownership, current assessment, resource limits, completed work, deadlines and references.
- [ ] Deduplicate callbacks by delivery ID. Restore missed messages after reconnect. Cancel obsolete reminders and define how the final closure reply reaches a closed conversation.

[Central setup](https://github.com/rajr550/winter-crop-protection/blob/main/central%20system/README.md) · [Integration gaps](https://github.com/rajr550/winter-crop-protection/blob/main/central%20system/INTEGRATION.md) · [OpenAPI contract](https://github.com/rajr550/winter-crop-protection/blob/main/central%20system/contracts/openapi.json)

### Member 2 · Conversation agent

- [ ] Connect the existing worker to Member 1’s HTTPS API, shared database and FIFO queue. Reserve a conversation before processing its first event. Adapt the storage helpers to Member 1’s database transaction.
- [ ] Reject duplicate and mismatched events. Persist the reply, processing receipt and delivery outbox entry before acknowledging the queue message.
- [ ] Route farmer questions through the existing read tools. Use Bedrock for language interpretation and explanations. Keep approval checks, writes and retries in Python.
- [ ] Distinguish hypothetical previews from reported changes. A preview must never edit resources or publish a replacement plan.
- [ ] Verify the advisor’s evidence, forecast freshness and combined resource totals. Prefer coverage of critical plots, then high-risk plots, then moderate-risk plots, then lower cost.
- [ ] Recheck the current assessment, resource version and incident status after slow calls. If the record changed, reload it and request fresh consent where needed.
- [ ] Deliver the saved reply through central. Request a `TASK_REMINDER` 30 minutes before the earliest pending deadline when time permits. Ignore obsolete reminders.

[Worker](https://github.com/rajr550/winter-crop-protection/blob/main/agent/worker.py) · [Storage helpers](https://github.com/rajr550/winter-crop-protection/blob/main/agent/store.py) · [API clients](https://github.com/rajr550/winter-crop-protection/blob/main/agent/tools.py) · [Plan validation](https://github.com/rajr550/winter-crop-protection/blob/main/agent/planning.py)

### Member 3 · Agricultural intelligence

- [ ] Agree with Member 1 on a shared synthetic catalogue for integration tests. Define stable task IDs, equipment, durations, quantities, units, deadlines and evidence fields.
- [ ] Build the operational catalogue separately. Record the original source, publication date, exact district, crop, growth stage, conditions, exclusions and reviewer decision. Keep unsupported actions out.
- [ ] Validate the planner against actual central data shapes. Account for all plots together, including water, workers, electricity, cover area, budget, equipment availability and time.
- [ ] Replan when weather or resources change. Avoid previously rejected, failed or infeasible work. Preserve IDs for unchanged tasks and replace expired tasks with new IDs.
- [ ] Return pending tasks with unique priorities, reasons, required resources, deadlines, reviewed references, total cost and remaining risks. Use English, Hindi or Marathi as requested. Hinglish maps to `hi`.
- [ ] Return a successful empty result when no supported option fits. Keep service failures distinguishable from an empty result. Never update farm records or send alerts.
- [ ] Add S3, Titan embeddings and PostgreSQL with pgvector after the document review process is ready. Retrieval must preserve source traceability and applicability checks.

[Advisor setup](https://github.com/rajr550/winter-crop-protection/blob/main/README-Member-3.md) · [Evidence review](https://github.com/rajr550/winter-crop-protection/blob/main/agentic-intelligence/intelligence/knowledge_base/REVIEW.md) · [Advisor contract](https://github.com/rajr550/winter-crop-protection/blob/main/agentic-intelligence/shared/contracts/advisor-v1.md)

## Interfaces to agree on before coding

| Interface | Agreement |
|---|---|
| Queue | One `crop-agent-v1.fifo` queue. Use `farmer_id` as the message group and `event_id` for deduplication. Keep a separate FIFO dead-letter queue. |
| Events | `FROST_DETECTED`, `FROST_ESCALATED`, `FORECAST_UPDATED`, `RESOURCE_UPDATED`, `USER_MESSAGE`, `FOLLOWUP_DUE`, `FROST_RESOLVED` |
| Shared storage | Apply central migrations through 006 and the worker schema to an isolated PostgreSQL database. Choose a single writer for each record and a shared transaction for message acceptance. Applying both schemas alone leaves two histories. |
| Service identity | Use short-lived HS256 bearer tokens from `crop-agent-v1`, with a 60-second expiry, exact HTTP method and path, and audience `central` or `advisor`. Use distinct signing secrets and verify the caller’s scope. |
| Central reads | Member 2 retrieves the farmer profile, farm and plots, weather, risk, resources, incident and current plan. |
| Central writes | `PATCH /api/v1/farms/{farm_id}/resources`, `PUT /api/v1/incidents/{incident_id}/plan`, `POST /api/v1/incidents/{incident_id}/followups` |
| Delivery | `POST /internal/v1/deliveries` carries the delivery ID, farmer ID and response frame. |
| Guidance | `search_guidance` calls `POST /internal/v1/guidance` for supported explanations. |
| Optimization | `optimize_resources` calls `POST /internal/v1/optimize` for a plan or preview. Return one proposal, up to 20 options, or null when none qualifies. |
| Timing | Agree on a test clock. Use timezone-aware future deadlines no later than frost onset or an earlier farmer deadline. Reject stale weather. |

[Full handoff and token claims](https://github.com/rajr550/winter-crop-protection/blob/main/HANDOFF.md) · [Sample request](https://github.com/rajr550/winter-crop-protection/blob/main/examples/combined-request.json) · [Sample response](https://github.com/rajr550/winter-crop-protection/blob/main/examples/combined-response.json) · [Proposal schema](https://github.com/rajr550/winter-crop-protection/blob/main/examples/proposal.schema.json)

## First joint test

Use a synthetic Jaipur farm with four acres of wheat, three acres of tomatoes, 8,000 L of water, a working pump, three workers and a ₹4,000 budget.

1. **Detect.** Stop the worker. Member 1 detects high frost risk, creates an incident, alerts the farmer and queues one event.
2. **Plan.** Start the worker. Member 2 loads the farm and asks Member 3 for options. Member 1 validates the selected proposal and saves the initial plan.
3. **Report.** The farmer sends “Pump kharab ho gaya aur paani bhi bas 1000 litre bacha hai.” The worker proposes setting pump availability to false and water to 1,000 L. The saved resources are still unchanged.
4. **Confirm.** The authenticated client sends a structured `CONFIRMATION_RESPONSE` tied to the prompt. Plain chat text alone cannot authorize a write. Apply both changes in one update.
5. **Replan.** The new plan must respect the 1,000 L limit and exclude pump-dependent work. Both connected clients should see one revised plan. If no verified option fits, explain the gap.
6. **Replay.** Repeat the event, approval and delivery. Verify one resource update, one plan revision and one visible reply per event. Restart the worker and recover the history.
7. **Close.** Resolve the incident. Cancel future reminders and reject late attempts to publish a plan.

**Also test** a declined or expired approval, a competing resource edit, a forecast change during generation, an unavailable advisor and an unrelated farmer attempting to access the conversation. In a separate pump-only test, verify that the original 8,000 L remains unchanged.

## Implementation order

| Step | Owners | Completion check |
|---|---|---|
| 1. Agree on contracts | All three | Shared test farm, clock, event examples, task catalogue and token rules |
| 2. Connect central and worker | Members 1 and 2 | One committed event creates one recoverable conversation and reply |
| 3. Validate dynamic proposals | Members 1 and 3 | Central accepts supported tasks and rejects stale or unsupported ones |
| 4. Connect the advisor | Members 2 and 3 | Both signed HTTPS routes work with central data, including previews and failures |
| 5. Run the joint test locally | All three | The complete scenario passes with PostgreSQL, emulated SQS and a scripted client |
| 6. Test live dependencies | All three | One controlled SQS and Bedrock run, verified cleanup and recorded usage |
| 7. Connect the frontend and deploy | All three | Reconnect, notifications, access isolation and device receipt verified |

## Local checks available now

Run from the repository root in PowerShell after following each service’s setup guide. Keep the two Python environments separate. These are independent baseline checks. The full joint test above is still planned.

```powershell
# Member 1. Temporary PostgreSQL and two local WebSocket clients
Push-Location "central system"
.\.venv\Scripts\python.exe -X utf8 -m services.central.phase3
Pop-Location

# Members 2 and 3. Signed local HTTPS with synthetic evidence
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --member3 --chat

# Member 2. Emulated AWS queue and scripted model responses
.\.venv\Scripts\python.exe -X utf8 -m agent.aws_check
```

In the interactive demo, try `guidance water`, `what if pump failed`, `pump failed`, `yes`, `plan` and `quit`. The demo translates the confirmation into a structured response.

## AWS rollout

Keep continuous cloud services off during local integration. For the first live test, use synthetic records, separate least-privilege IAM roles and a bounded request count. Verify cleanup and cost before scaling.

| Service | Proposed responsibility |
|---|---|
| SQS FIFO and dead-letter queue | Member 1 publishes. Member 2 consumes. Agree on one queue owner. |
| RDS PostgreSQL | Members 1 and 2 share application records with scoped access. Member 3 manages its evidence index separately. |
| Bedrock Nova | Member 2 handles language requests. Configure the model region independently if using US East alongside Mumbai infrastructure. |
| S3, Titan Embeddings and pgvector | Member 3 stores and retrieves reviewed source material. |
| EventBridge Scheduler | Member 1 runs monitoring and follow-ups. |
| ECS Fargate, CloudWatch, Secrets Manager and IAM | All three coordinate deployment, monitoring, secret storage and permissions. |

Keep secrets, access keys, raw farmer conversations and location details out of Git and shared test reports. Repository links in this document require access to the private team repository.
