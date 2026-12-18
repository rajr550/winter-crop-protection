# Winter Crop Protection · Agent and agricultural advisor

The Python worker consumes protocol 1.0 events, selects tools for farmer messages, validates plans, requests approval for resource changes, requests follow-ups and persists chat replies. Member 1 owns continuous monitoring, dashboard information, detecting changes, triggering events, scheduling and delivery to devices. Member 3 owns knowledge retrieval and agricultural optimisation. Member 2 only acts when S1 sends a turn or an event.

## What the worker handles

- Combine water, workers, power, pump status, cover area and budget in one versioned change. The farmer sees all differences and approves or refuses them together. Relative worker reports use the saved baseline.
- Record incident-specific time limits, unavailable equipment and feedback on numbered tasks. Request revised options for failed, rejected, infeasible or overdue work. Explain priorities using S1 risk and the validated planner's reasons and sources.
- Pass S1 weather changes and all at-risk plot stages and sowing dates to the planner. Compare up to 20 reviewed options by critical, high and moderate plot coverage, then total cost. Reject options exceeding aggregate capacities, deadlines or a requested price reduction. Report plots without actions.
- Keep previews read-only for farm resources and plans. A conversation transcript is still retained. Missing growth stages, ambiguous changes and stale data prompt clarification or an uncertainty message.

See [the combined conversation](examples/combined-turn.json) and [planner request](examples/combined-request.json).

## Run Member 2 with Member 3

For optional Bedrock evidence assessment, Titan embeddings, S3 ingestion,
PostgreSQL vector search and the private Fargate service, see the
[advisor deployment and verification guide](infra/ADVISOR.md). The local
workflow below remains independent of AWS.

Start in the repository root with Python 3.11. The joint demo uses the worker in
`agent/` and the actual advisor code in `agentic-intelligence/intelligence/`.
The farm, weather, evidence, costs and central writes are simulated. The two services
communicate using signed POSTs over certificate-verified loopback HTTPS. The
temporary certificate and signing key are isolated to this run. No AWS account is needed.

~~~powershell
python -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r requirements-integration.txt
& $python -X utf8 -m agent.demo --member3 --lang en
& $python -X utf8 -m agent.demo --member3 --chat --frames
& $python -X utf8 -m unittest -v
~~~

Try `guidance water`, `what if pump failed`, `pump failed`, `yes`, `plan` and
`why 1`. Guidance and previews leave farm data unchanged. Only the confirmed
change updates the simulated resource version and triggers a replacement plan.
The automatic demo also checks duplicate delivery. Choose `--lang hi` or
`--lang mr` for Hindi or Marathi output.

**Field use is pending review.** The operational catalogue contains zero approved
actions. The operational advisor returns null until reviewed rules are supplied.
See [Member 3 setup and evidence limits](README-Member-3.md) and the
[internal contract](agentic-intelligence/shared/contracts/advisor-v1.md).

## Run the worker with its original planner fixture

Use Python 3.10–3.12 in the project root. On the original development machine the offline demo can run immediately with `python -X utf8 -m agent.demo --lang hi`. For a fresh checkout on Windows run the following in PowerShell.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --lang en
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --lang hi --frames
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --lang mr --chat
~~~

For an interactive test run `python -X utf8 -m agent.demo --chat`. Enter these lines separately.

~~~text
risk
water 2000, electricity 2 hours, 1 worker absent, budget 500, tractor broken, time 45 min
yes
resources
why 1
what if power outage, no covers
cheaper
task 1 failed
plan
reset limits
quit
~~~

Other commands include `pump failed`, `pump fixed`, `covers 1.5 acres`, `workers 3`, `1 worker joined`, `task 2 rejected`, `task 1 infeasible`, `task 1 missed`, `replan`, `पानी 500 लीटर, मजदूर 1` and `पाणी 500 लिटर, कामगार 1`. The demo converts yes/no to a structured response only while a prompt is pending. In production the authenticated gateway supplies that response. Plain user text cannot approve a write.

Each offline run starts a new in-memory SQLite database. Interactive mode uses two synthetic plots. The automatic smoke test retains the v1 pump scenario. The local planner uses fictional costs and actions for software testing. Free-form conversations require a configured model.

## Run the event worker

Install dependencies and apply [the schema](agent/schema.sql) on the shared PostgreSQL instance. Set DATABASE_URL, QUEUE_URL, AWS_DEFAULT_REGION, CENTRAL_URL and CENTRAL_SIGNING_KEY. Set ADVISOR_URL and ADVISOR_SIGNING_KEY to connect Member 3. The default model requires BEDROCK_MODEL_ID. See [the integration agreement](HANDOFF.md) before enabling real writes.

~~~powershell
python -m agent.worker
~~~

For a deployment using only explicit commands, set `MODEL_PROVIDER=commands`. This uses the real queue, database, central API and planner adapters with a restricted command vocabulary and no model calls. The worker never imports the simulated farm or planner. The Bedrock and OpenAI routers use the same [validated decision format](examples/decision.schema.json).

## Try the real model

Use an AWS identity with permission to invoke a regional Bedrock model supporting Converse tool use. Set the region and model to values available in your account. This command makes billable model calls with the demo conversation. The remaining services stay simulated.

~~~powershell
$env:AWS_DEFAULT_REGION = 'your-region'
$env:BEDROCK_MODEL_ID = 'your-regional-model-id'
python -X utf8 -m agent.demo --lang hi --chat --live-model
~~~

Use the Python executable from your virtual environment if it is not activated. For OpenAI set `MODEL_PROVIDER=openai`, `OPENAI_API_KEY` and optionally `OPENAI_MODEL` (default `gpt-6.2-sol`). The supplied AWS stack uses Bedrock. The selected provider receives the current message and up to eight preceding messages. Use synthetic accounts until data handling is approved.

## What runs where

| Component | Implementation |
| --- | --- |
| Queue | SQS FIFO, one item per poll, 120 s visibility with 40 s renewal, DLQ after five receives |
| Worker | Python state machine, one process per ECS Fargate task, two tasks by default |
| Dialogue | Bedrock Converse or OpenAI Responses chooses a typed intent and optional resource change. The worker executes fixed tools and renders grounded English, Hindi or Marathi messages. |
| Memory | Shared PostgreSQL, suitable for RDS, with per-farmer locks, scoped transcripts, language preference, operation records and delivery outbox |
| Scheduling | Worker requests a check 30 minutes before the earliest pending deadline when time permits. S1 manages EventBridge Scheduler and cancellation. |
| Operations | CloudFormation, ECR image, IAM roles, Secrets Manager injection, CloudWatch logs and alarms |

The worker cannot issue arbitrary SQL or URLs from model output. It withholds plans when weather is stale, evidence is missing, deadlines have passed or known capacities are exceeded. Member 3 must validate the science, source authenticity and detailed scheduling. A reviewed flag is a trust assertion from that service. S1 must revalidate at commit time. When the model is unavailable the user gets a localised fallback. The first critical alert is always independent of the agent.

## Verify

Use the environment with `requirements-integration.txt` installed for combined
test discovery. The two production services keep separate dependency files.

~~~powershell
python -X utf8 -m unittest -v
python -X utf8 tests/run_postgres.py
python -X utf8 -m agent.examples
~~~

The first command skips the PostgreSQL concurrency check unless TEST_DATABASE_URL points at an isolated test database. The second runs the whole suite with a disposable password-protected loopback cluster using PostgreSQL 18 on Windows. Set PG_BIN if installed elsewhere. Simulated errors in the test log exercise retry paths. The third regenerates synthetic JSON examples with fresh expiry times and deadlines.

The joint tests exercise both advisor routes over local HTTPS, with a synthetic S1 and SQLite. Bedrock and SQS use botocore stubs. Live S1, model calls, cloud deployment and device delivery require separate integration checks.

## Integration guides

- [Member 1 and Member 3 handoff](HANDOFF.md)
- [Cloud deployment](infra/README.md)
- [Queue event](examples/event.json), [approval flow](examples/confirmation.json), [planner request](examples/member3-request.json), [planner response](examples/member3-response.json)
- [Conversation database](agent/schema.sql), [worker](agent/worker.py), [orchestration](agent/engine.py), [plan checks](agent/planning.py)
