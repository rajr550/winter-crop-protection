# Winter Crop Protection · Member 2

The Python worker consumes protocol 1.0 events, selects tools for farmer messages, validates plans, requests approval for resource changes, schedules checks and persists chat replies. The frontend is deferred. Member 1 owns central state and delivery to devices. Member 3 owns knowledge retrieval and agricultural optimisation.

## Run the demo

Use Python 3.10–3.12 in the project root. On the original development machine the offline demo can run immediately with `python -X utf8 -m agent.demo --lang hi`. For a fresh checkout on Windows run the following in PowerShell.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --lang en
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --lang hi --frames
.\.venv\Scripts\python.exe -X utf8 -m agent.demo --lang mr --chat
~~~

For interactive use, try `weather`, `resources`, `pump failed`, `yes`, `plan` and `quit`. The fixture also understands `मेरा पानी का पंप खराब हो गया है` and `पंप बंद आहे`. The demo converts yes/no to a structured response only while a prompt is pending. In production the authenticated gateway supplies that response. Plain user text cannot approve a write.

Each offline run starts a new in-memory SQLite database. The default script simulates S1 publishing an incident and prior plan revisions. It confirms the failed pump, checks resources v5 → v6 and plan v3 → v4, then replays the same event. The weather, farm, sources and plan are synthetic. The offline router matches a small vocabulary. No real agricultural advice or measured loss reduction is demonstrated.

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

~~~powershell
python -X utf8 -m unittest -v
python -X utf8 tests/run_postgres.py
python -X utf8 -m agent.examples
~~~

The first command skips the PostgreSQL concurrency check unless TEST_DATABASE_URL points at an isolated test database. The second runs the whole suite with a disposable password-protected loopback cluster using PostgreSQL 18 on Windows. Set PG_BIN if installed elsewhere. Simulated errors in the test log exercise retry paths. The third regenerates synthetic JSON examples with fresh expiry times and deadlines.

The local verification run passed 28 tests, including PostgreSQL concurrency. Bedrock and SQS used botocore stubs. HTTP tests used mocked transports. The AWS template passed cfn-lint. A live model, real S1 and Member 3 services, AWS deployment and device delivery still need an integrated run.

## Integration guides

- [Member 1 and Member 3 handoff](HANDOFF.md)
- [Cloud deployment](infra/README.md)
- [Queue event](examples/event.json), [approval flow](examples/confirmation.json), [planner request](examples/member3-request.json), [planner response](examples/member3-response.json)
- [Conversation database](agent/schema.sql), [worker](agent/worker.py), [orchestration](agent/engine.py), [plan checks](agent/planning.py)
