# Winter Crop Protection

**Team handoff** — [Start the integrated PWA and backend on Windows](TEAM-START.md).
For the existing private AWS account, follow [the continuation guide](infra/TEAM-AWS.md).
Earlier phase documents describe historical experiments.

Start with the [central backend](central%20system/README.md), [worker and advisor demo](#run-member-2-with-member-3) or [agricultural advisor](README-Member-3.md). The [three-service integration checklist](central%20system/INTEGRATION.md) tracks outstanding work on authentication, shared conversation storage and plan validation.

## Member 2 · conversation worker

The Python worker consumes protocol 1.0 events, selects tools for farmer messages, validates plans, requests approval for resource changes, requests follow-ups and persists chat replies. Member 1 owns continuous monitoring, dashboard information, detecting changes, triggering events, scheduling and delivery to devices. Member 3 owns knowledge retrieval and agricultural optimisation. Member 2 only acts when S1 sends a turn or an event.

## What the worker handles

- Answer follow-ups using the last eight messages and fresh tool results. Bedrock Converse and the OpenAI Responses API support the same eight [read tools](examples/read-tools.json). English, Hindi, Marathi and Roman Hindi mixed with English (Hinglish) are supported by the model path.
- Combine water, workers, power, pump status, cover area and budget in one versioned change. The farmer sees all differences and approves or refuses them together. Relative worker reports use the saved baseline.
- Record incident-specific time limits, unavailable equipment and feedback on numbered tasks. Request revised options for failed, rejected, infeasible or overdue work. Explain priorities using S1 risk and the validated planner's reasons and sources.
- Pass S1 weather changes and all at-risk plot stages and sowing dates to the planner. Compare up to 20 reviewed options by critical, high and moderate plot coverage, then total cost. Reject options exceeding aggregate capacities, deadlines or a requested price reduction. Report plots without actions.
- Keep previews read-only for farm resources and plans. A conversation transcript is still retained. Missing growth stages, ambiguous changes and stale data prompt clarification or an uncertainty message.

See [the combined conversation](examples/combined-turn.json) and [planner request](examples/combined-request.json).

## Test the AWS integration offline

Run these commands from the project folder on the original Windows laptop. No AWS credentials, deployment or live model are needed.

~~~powershell
$env:PYTHONPATH = ".localdeps"
python -X utf8 -m agent.aws_check
python -X utf8 -m agent.aws_check --chat
~~~

On a fresh checkout, create a virtual environment with `python -m venv .venv` and run `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`. Use that Python executable for both commands above and skip the PYTHONPATH line.

The check blocks network connections and uses synthetic credentials. Boto3 talks to in-process Moto for STS and SQS FIFO. Botocore supplies scripted Bedrock Converse responses. A synthetic central system sends a frost event twice, then a question, a water and pump report and a confirmation. Expect `PASS`, four deliveries to a local gateway, and plan version 2. SQLite, the farm and the planner are local. No messages reach a device.

Interactive mode uses the same queue and worker with the offline command parser. Try these lines in order, or add `--lang hi` or `--lang mr` to change the reply language.

~~~text
Mere paas sirf 1000 litre paani hai aur pump kharab hai
haan
resources
quit
~~~

The worker asks for approval before updating either value. Each session starts fresh. The offline check has no live switch. The separate worker and Bedrock demo require an explicit `--allow-aws` flag for live AWS access.

## One live Bedrock message

Use [the Bedrock test](agent/bedrock_trial.py) for synthetic resource reports only. It sends the example to Amazon Nova Micro in us-east-1 through the existing Converse router. The test allows one inference request, up to 256 output tokens, with SDK retries disabled. It prints the AWS request ID, token usage, validated decision and local worker response. It does not send a message to SQS or save a resource change.

The one-time test credentials are removed at the end of the operator-run trial. For future runs use a non-root identity with bedrock:InvokeModel on `arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0` and the same credential sources as the SQS trial. Each live run can incur charges.

~~~powershell
$env:PYTHONPATH = ".localdeps"
python -X utf8 -m agent.bedrock_trial --allow-aws
~~~

Add `--text "Only 700 litres of water remain and my pump has stopped working"` to try another report. Compare the extracted amounts and equipment status with your message before trusting a proposal. To test the worker offline instead, run `python -X utf8 -m agent.aws_check --chat`.

## One-time live SQS trial

The [trial](agent/aws_trial.py) creates two randomly named, encrypted FIFO queues in Mumbai (ap-south-1). It sends three synthetic events, runs the local worker, checks the replies and deletes both queues. Existing queues and the production worker configuration are left alone. AWS usage may incur costs.

The live run on 18 December 2026 produced three replies. A simulated frost incident created plan 1. The farmer reported 1,000 L and a broken pump. After approval, the worker saved both values and produced plan 2. The check verified removal of both queues. The test used a local farm, SQLite, command parser, planner and gateway. It did not call Bedrock or send a phone notification.

For a future trial, use an authorised non-root identity. The one-time IAM user and key were removed. The trial never creates IAM credentials. Use a dedicated AWS CLI login profile named `crop-trial` with `requirements-trial.txt` installed, or use one of the alternate sources below.

~~~powershell
python -X utf8 -m agent.aws_trial --allow-aws
~~~

- With `--source env`, provide CROP_AWS_ACCOUNT_ID, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and AWS_SESSION_TOKEN for temporary credentials through the process environment.
- With `--source local`, the same fields are read from `%LOCALAPPDATA%\WinterCrop\private\trial.env` on Windows. This optional plaintext file uses one KEY=value per line. Keep it outside the repository and cloud sync. Prefer short-lived credentials. Never use root keys.
- Restrict SQS access to the test queues. The required actions are GetQueueUrl, CreateQueue, GetQueueAttributes, SendMessage, ReceiveMessage, ChangeMessageVisibility, DeleteMessage and DeleteQueue. Names use `crop-trial-<random hex>-events.fifo` and `crop-trial-<same hex>-review.fifo`.
- Wait for the verified removal message. If the process is forcibly terminated, check the exact printed queue names in Mumbai. The ten-minute retention setting expires messages only. Queues require explicit deletion.

## Run Member 2 with Member 3

For optional Bedrock evidence assessment, Titan embeddings, S3 ingestion,
PostgreSQL vector search and the private Fargate service, see the
[advisor deployment and verification guide](infra/ADVISOR.md). The local
workflow below remains independent of AWS.

Start in the repository root with Python 3.11 or 3.12. The joint demo uses the worker in
`agent/` and the actual advisor code in `agentic-intelligence/intelligence/`.
The farm, weather, evidence, costs and central writes are simulated. The two services
communicate using signed POSTs over certificate-verified loopback HTTPS. The
temporary certificate and signing key are isolated to this run. No AWS account is needed.

~~~powershell
python -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r requirements-integration.txt -r requirements-dev.txt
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

Try this short exchange in command mode. The terminal turns `haan` or `nahi` into a structured response to the pending confirmation only.

~~~text
Mere paas sirf 2000 litre paani hai aur pump kharab hai.
haan
Aur paani?
why 1
Kyun?
quit
~~~

## How the model answers

1. The worker loads the authenticated farmer, conversation and resource version. The model can look up the profile, plots, forecast, risk, resources, current plan, reviewed guidance or a hypothetical optimisation. It receives the results and decides what else it needs. Calls use the worker's identity and fixed routes. The model cannot choose another farmer or supply an endpoint.
2. A question gets up to five routing rounds with at most four reads in a round and eight unique reads in total. Once the model reads a tool result, it cannot start a write workflow in that turn. A farmer reporting an actual change goes directly to the structured proposal workflow. Confirmation and event processing stay under Python control.
3. The worker checks plan feasibility and source metadata before showing an intervention. For conversational questions, the model writes a short answer citing numbered facts internally. The worker checks line references and numeric values. A separate call to the same model checks support, caveats, language and whether the summary adds instructions. If either generation step fails, the worker keeps the factual response. These checks cannot establish scientific accuracy.
4. Original plan details, safety warnings, simulation labels and references stay visible. The worker rechecks incident, forecast freshness, task deadlines and saved plan versions for replies with evidence. A closed incident supersedes old guidance. The final response is saved once per event.

For example, ask “Why is the tomato plot first?” and then “What if there's no power?” A preview leaves farm records and the published plan unchanged. For real services, the agricultural recommendations still come from Member 3. When that service is absent or returns unsupported material the agent withholds advice.

## Run the live event worker only after approving AWS costs

Install dependencies and apply [the schema](agent/schema.sql) on the shared PostgreSQL instance. Set DATABASE_URL, QUEUE_URL, AWS_DEFAULT_REGION, CENTRAL_URL and CENTRAL_SIGNING_KEY. Set ADVISOR_URL and ADVISOR_SIGNING_KEY to connect Member 3. The default model requires BEDROCK_MODEL_ID. See [the integration agreement](HANDOFF.md) before enabling real writes.

~~~powershell
python -m agent.worker --allow-aws
~~~

Set `CROP_AWS_ACCOUNT_ID` to the intended 12-digit account ID before startup. STS checks the account and rejects root credentials. The worker validates the regional queue URL, encryption, visibility and dead-letter policy before polling. See the [deployment guide](infra/README.md) for permissions. Even with `MODEL_PROVIDER=commands`, this worker uses a real queue and database. The Bedrock and OpenAI routers use the same [validated decision format](examples/decision.schema.json).

## Try the real model

Use an AWS identity with permission to invoke a regional Bedrock model supporting Converse tool use. Set the region and model to values available in your account. This command makes billable model calls with the demo conversation. The remaining services stay simulated.

~~~powershell
$env:AWS_DEFAULT_REGION = 'your-region'
$env:CROP_AWS_ACCOUNT_ID = 'your-12-digit-account-id'
$env:MODEL_PROVIDER = 'bedrock'
$env:BEDROCK_MODEL_ID = 'your-regional-model-id'
python -X utf8 -m agent.demo --lang hi --chat --live-model --allow-aws
~~~

Use the Python executable from your virtual environment if it is not activated. For OpenAI configure OPENAI_API_KEY securely outside the repository. Set OPENAI_MODEL to a tool-capable model available in your account if the configured default is unavailable.

~~~powershell
$env:MODEL_PROVIDER = 'openai'
python -X utf8 -m agent.demo --lang en --chat --live-model
~~~

The supplied AWS stack uses Bedrock. A conversational turn can consume up to seven model requests including drafting and review, before network retries. The selected provider receives the current text, up to eight preceding messages, requested observations and relevant validated plan information. Avoid putting personal information in messages. Use synthetic accounts until data handling is approved. The model's original output never authorises a resource write.

## What runs where

| Component | Implementation |
| --- | --- |
| Queue | SQS FIFO, one item per poll, 120 s visibility with 40 s renewal, DLQ after five receives |
| Worker | Python state machine, one process per ECS Fargate task, zero tasks by default |
| Dialogue | Bedrock Converse or OpenAI Responses selects tools and produces checked conversational summaries. The worker keeps deterministic fallbacks and preserves the v1 en, hi and mr wire codes. Hinglish uses hi. |
| Memory | Shared PostgreSQL, suitable for RDS, with per-farmer locks, scoped transcripts, language preference, operation records and delivery outbox |
| Scheduling | Worker requests a check 30 minutes before the earliest pending deadline when time permits. S1 manages EventBridge Scheduler and cancellation. |
| Operations | CloudFormation, ECR image, IAM roles, Secrets Manager injection, CloudWatch logs and alarms |

The worker cannot issue arbitrary SQL or URLs from model output. It withholds plans when weather is stale, evidence is missing, deadlines have passed or known capacities are exceeded. Member 3 must validate the science, source authenticity and detailed scheduling. A reviewed flag is a trust assertion from that service. S1 must revalidate at commit time. When the model is unavailable the user gets a localised fallback. The first critical alert is always independent of the agent.

## Verify

Use the root environment with `requirements-dev.txt` and `requirements-integration.txt` installed for combined test discovery. The central backend uses its own [environment and tests](central%20system/README.md).

~~~powershell
python -X utf8 -m unittest -v
python -X utf8 tests/run_postgres.py
python -X utf8 -m agent.examples
~~~

The first command skips the PostgreSQL concurrency check unless TEST_DATABASE_URL points at an isolated test database. The second runs the whole suite with a disposable password-protected loopback cluster using PostgreSQL 18 on Windows. Set PG_BIN if installed elsewhere. Simulated errors in the test log exercise retry paths. The third regenerates synthetic JSON examples with fresh expiry times and deadlines.

The joint tests exercise both advisor routes over local HTTPS with simulated central data. The [central contract test](tests/test_central_contract.py) checks the worker's outbound JSON against Member 1's OpenAPI schemas. The AWS tests use emulation and SDK stubs. The three services still need a joint live run.

## Integration guides

- [Member 1 and Member 3 handoff](HANDOFF.md)
- [Cloud deployment](infra/README.md)
- [Queue event](examples/event.json), [approval flow](examples/confirmation.json), [planner request](examples/member3-request.json), [planner response](examples/member3-response.json)
- [Conversation database](agent/schema.sql), [worker](agent/worker.py), [orchestration](agent/engine.py), [plan checks](agent/planning.py)
