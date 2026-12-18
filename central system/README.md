# Central system (S1)

S1 is the FastAPI and PostgreSQL backend for winter crop protection. It registers farms, records forecasts, manages frost incidents and validates resource edits and protection plans. It also serves the dashboard, inbox, conversation history and WebSocket gateway.

**Start with the pump failure demo.** It runs on one computer with a scripted worker, two real loopback WebSocket clients and recorded queue and push deliveries. It needs no cloud credentials. See [integration instructions](INTEGRATION.md) before connecting the team services.

## Run on Windows x64

Install Git and uv. In PowerShell at the repository root, run the following. Keep this environment separate from the agent environment in the parent folder. The local runner requires Python 3.12 and the Windows binaries bundled with pgserver. It starts PostgreSQL on a free loopback port and applies the migrations itself.

~~~powershell
Set-Location 'central system'
uv sync --frozen --python 3.12
.\.venv\Scripts\python.exe -m services.central.phase3
~~~

The last line should read:

~~~text
PASS | pump off | water 8000 L | resources 5 -> 6 | plan 3 -> 4 | two sockets updated
~~~

The scenario starts from a synthetic Jaipur farm. The farmer confirms the broken pump in Hindi. S1 applies the edit once, preserves the water balance, hides the obsolete plan, checks the replacement and notifies both clients. Inspect the latest result in .local/phase3-report.json.

## Inspect the API

~~~powershell
.\.venv\Scripts\python.exe -m services.central.phase3 --serve
~~~

After PASS, open [Swagger UI](http://127.0.0.1:8002/docs). In **Authorize**, paste just the A token from .local/phase3-tokens.json. Do not include quotes or the Bearer prefix. Select **GET /api/v1/dashboard → Try it out → Execute** with farm_id empty. Expect HTTP 200, HIGH and active_plan.version 4. Account B should see an empty dashboard. Ctrl+C stops the server. Restart to reset the temporary database and renew local tokens.

## Other commands

Run each command from this directory with the environment above.

| PowerShell | What to expect |
| --- | --- |
| <code>.\.venv\Scripts\python.exe -m pytest -q</code> | Isolated PostgreSQL tests including retries, ownership and concurrency |
| <code>.\.venv\Scripts\python.exe -m services.central.demo --smoke</code> | Loopback dashboard check using the persistent demo database |
| <code>.\.venv\Scripts\python.exe -m services.central.replay</code> | Six simulation checkpoints, one conversation, four warnings and final closure |
| <code>.\.venv\Scripts\python.exe -m services.central.replay --serve-step 4</code> | CRITICAL dashboard at [port 8001](http://127.0.0.1:8001/docs), token A in .local/replay-tokens.json |
| <code>.\.venv\Scripts\python.exe -m services.central.monitor --once</code> | Separate network-enabled Open-Meteo check for the Jaipur fixture, cached until next fetch |

## Code and operating limits

- [services/central](services/central) contains the API, monitoring, incident, planning, delivery and replay modules. [db/migrations](db/migrations) contains the Alembic revisions.
- [contracts](contracts) contains request and event schemas. [fixtures](fixtures) contains synthetic examples. [tests](tests) contains the integration checks.
- [Phase 1](PHASE1.md), [Phase 2](PHASE2.md) and [Phase 3](PHASE3.md) are historical engineering notes. Use this README for current startup instructions.
- The pilot uses local authentication and loopback HTTP. Never share .local, .venv, passwords or bearer tokens. The root Dockerfile builds the agent. The optional compose file here defines a database only.
- Forecast retrieval is separate from the simulated frost rules. Live risk remains UNKNOWN without reviewed rules. The task catalogue is fictional and unsuitable for field recommendations. Real SQS and browser delivery require separate setup and verification.
