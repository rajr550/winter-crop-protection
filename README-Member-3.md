# Winter Crop Protection | Member 3

Run the [local five-crop evidence review](agentic-intelligence/intelligence/knowledge_base/FROST.md)
to inspect real agricultural references, scenario results and missing field approvals.

The [Member 2 worker](agent/) calls the [Member 3 service](agentic-intelligence/intelligence). The service reads a structured snapshot and returns a single proposal or null. It does not change farm records, publish a plan, contact farmers, call an LLM or start AWS resources.

**Readiness** — The software is ready for joint simulation. There are **zero approved field interventions**. Real requests therefore return success with null data. The [evidence register](agentic-intelligence/intelligence/knowledge_base/source-review.json) records why the available bulletin cannot authorize the Jaipur examples. Do not use the demonstration tasks as farming instructions.

## Run a local demonstration

The optional [AWS retrieval and deployment guide](infra/ADVISOR.md) covers
reviewed S3 passages, Titan, pgvector, Converse and the separate indexing task.
Set ADVISOR_RETRIEVAL to bedrock only for the configured service. The default
is local and all simulation routes bypass cloud calls.

Use Python 3.11 in PowerShell from the project root. The virtual environment stays inside this folder.

~~~powershell
python -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r requirements-integration.txt
& $python -B -X utf8 -m agent.demo --member3 --chat
& $python -B -X utf8 -m unittest discover -s tests/member3 -v
Set-Location .\agentic-intelligence
& $python -B -X utf8 -m intelligence.smoke guidance --simulation
& $python -B -X utf8 -m intelligence.smoke optimize --simulation
& $python -B -X utf8 -m intelligence.local_https --check
~~~

Enter `quit` to exit the joint chat. The two smoke commands call the service in memory. The HTTPS check creates a temporary certificate, uses an ephemeral loopback port, verifies both responses and shuts down. No account or permanent signing key is needed. Static examples have historical timestamps. Both smoke commands refresh them automatically.

[Example outputs for 13 cases](agentic-intelligence/shared/mock_data/simulation-results.json) are reproducible from agentic-intelligence with `python -B -X utf8 -m intelligence.export_examples`. This also refreshes the input and rule schemas. The proposal schema and two original requests came from the team ZIP. The combined example assigns the fictional pump task to the critical wheat plot and a manual task to the high-risk tomato plot for ₹115 total. With one worker it retains the critical plot, reports the uncovered plot and costs ₹40.

## Connect Member 2 locally

Run from agentic-intelligence with the environment above. For an isolated session generate a fresh signing key in memory. For a shared deployment inject the same dedicated secret into both services through the team's secret manager. Never reuse CENTRAL_SIGNING_KEY. [Configuration example](agentic-intelligence/intelligence/.env.example) is a template only.

~~~powershell
$env:ADVISOR_SIGNING_KEY = & $python -c "import secrets; print(secrets.token_urlsafe(32))"
& $python -B -X utf8 -m intelligence.local_https
~~~

The server binds only to https://127.0.0.1:8443 and prints the local certificate path. In a second terminal using the same secret from your secure configuration, set ADVISOR_URL and SSL_CERT_FILE as printed and run these commands from agentic-intelligence with the virtual environment activated.

~~~powershell
python -B -X utf8 -m intelligence.smoke guidance
python -B -X utf8 -m intelligence.smoke optimize
~~~

These signed probes send simulation weather to the operational server. Expect HTTP 200 and null data. Use Ctrl+C to stop the server. The certificate changes on restart and expires after one day. Scope SSL_CERT_FILE to this local test process because other services need their usual trust roots. For deployment behind the team's HTTPS proxy, run `python -m uvicorn intelligence.api:create_app --factory --host 127.0.0.1 --port 8080` with the signing secret injected. Use a trusted HTTPS origin without a path for the worker. No live endpoint has been deployed.

## How the planner works

- [Contract and retry semantics](agentic-intelligence/shared/contracts/advisor-v1.md) describe authentication, response shape and status codes. Both routes check farm identity and validate outgoing proposals against Member 2's schema.
- [Vulnerability checks](agentic-intelligence/intelligence/vulnerability/scope.py) consume Member 1's risk levels. No independent frost threshold or forecast is generated. Rules match district, state, crop and stage exactly, with optional variety, soil and crop age. Only pre-onset work is supported. The pilot assumes at most two hours since the weather update, hourly coverage of the frost window in operational mode and a one-minute handoff allowance. Confirm these defaults with Member 1.
- [Retrieval](agentic-intelligence/intelligence/retrieval/candidates.py) checks allowed weather signals, temperatures, exclusions and prior tasks. General, priority and timing consider all matching actions. Water, equipment and covers filter guidance by catalogue topic. A plan always evaluates every eligible alternative.
- [Optimization](agentic-intelligence/intelligence/optimization/solver.py) uses exact dynamic programming for up to one whole-plot action per plot. It maximizes distinct critical, high and moderate plots in that order, then minimizes total cost. It does not estimate yield or financial savings. Each selected action includes setup and travel. Work runs serially to avoid equipment overlap. Workers are summed across tasks as required by Member 2, even on a serial schedule. Missing capacities cannot fund positive consumption. Rates round up to thousandths, costs to paise and durations to minutes. Unknown dependencies, undeclared central constraints and unapproved weather signals prevent a recommendation.
- The pilot accepts up to 100 supplied plots and returns up to 50 pending tasks. A search exceeding 50,000 states reports 503. No partial acreage, concurrent crews or dependent action chains are modeled. The wire format gives exclusions for equipment besides pumps. Confirm that every other required item is available before approving any such rule.

## Verification and merge checklist

The tests include the merged worker's Service, planning.select and simulated SQLite conversation. An independent grid enumerates 64 combinations of water, covers and budget. The tests check confirmation before a pump change, revision after approval, duplicate delivery, stale weather, strict savings, history, multilingual output, deadlines, evidence and token rejection. They do not measure field protection, prevented losses or live AWS delivery.

The worker tests import the checked-out `agent/` package directly. No assignment ZIP is required. From the repository root run `python -X utf8 -m unittest -v` for both suites.

1. Member 1 should confirm pilot districts, stage names, risk and weather freshness, equipment assumptions and available resource units.
2. Follow the [catalogue review procedure](agentic-intelligence/intelligence/knowledge_base/REVIEW.md) with a local agricultural reviewer before enabling any intervention.
3. Member 2 should confirm the [v1 adapter](agentic-intelligence/shared/contracts/advisor-v1.md), distribute a separate signing key securely, and configure the HTTPS origin. Repeat the confirmation test with an isolated S1 farm, including a competing version update and incident closure.
4. Keep secrets, certificates, environments and the original ZIP out of Git. Run the suite after merging and check that the worker and advisor integration tests run. The team owns the eventual AWS rollout and end-to-end delivery checks.
