# FarmSaathi · Winter crop protection

**Frost warnings that come with a plan, in the farmer's language.**

FarmSaathi watches the forecast for a small farm. When frost threatens, it tells the farmer which plot to protect first, what to do, and whether there is enough water, labour, power and money to do it. Farmers can talk to it in English, Hindi, Marathi or Hinglish ("paani bas 1000 ltr he aur pump me dikkat he"). Nothing on the farm record changes until the farmer confirms.

Built for **Winter Hacks 2026** by Atharva Dalvi, Raj Rane and Shiv Patil.

![FarmSaathi home screen: a frost warning for 19 Dec, 02:00–06:00 IST, over a 3D farm with tomato, wheat and water](frontend/design/pwa-desktop.png)

> **Demo only.** The farm, weather, costs and plans are simulated: a Jaipur farm on the evening of the current day (the clock stays at 18:00 IST), with frost forecast for 02:00–06:00 IST. Do not use the advice in a real field.

## The problem

A frost night can destroy a vegetable crop in a few hours. Smallholders usually get a generic weather warning, if they get one at all. That doesn't tell them which plot to save first when the pump is broken, only 1,000 litres of water are left and two workers didn't turn up. The decision has to be made in the evening, quickly, and often in a language other than English.

## What it does

| | |
|---|---|
| **Warns** | Central monitors the forecast per plot and crop stage, raises a frost incident and pushes it to the app's inbox. |
| **Plans** | The advisor ranks the at-risk plots and builds a task list (covering, irrigation timing, inspections) that fits the farm's real water, workers, power, pump and budget. |
| **Talks** | Farmers ask questions or report changes in plain language. Common farm questions are answered instantly from the farm's data, and a few general winter questions (frost protection, wheat irrigation, onion storage, mustard aphids, crop insurance, the Kisan helpline) have short written answers in all three languages. Anything else goes to a small local language model (Qwen2.5 1.5B), which can also give a short, labelled general answer in English. |
| **Asks before writing** | "Only 1000 litres left and the pump stopped" becomes a proposed change. The farmer confirms, Central saves a new resource version, and the plan is rebuilt (for example v3 → v4). |
| **Explains** | Each task shows why it is first, what it needs, and the source of the guidance. |

## Try it

**Live demo:** https://nua4vmzjp7.execute-api.ap-south-1.amazonaws.com/ (the username and password are in our submission form). The demo resets to the starting farm whenever the server restarts.

Things to try:

1. Tap the bell to read the frost warning, then open **My plan** (plan v3).
2. **Report a problem → Pump stopped**, confirm, and watch the plan update to v4.
3. In **Ask**, try:
   - `Will frost come tonight?`
   - `What should I do first?`
   - `आज रात पाला पड़ने की आशंका है। पानी कम है। पहले किस खेत को बचाऊँ?`
   - `आज रात्री दंव पडण्याची शक्यता आहे का?`
   - `paani bas 1000 ltr he aur pump me dikkat he`, then `haan` to confirm
   - `पाले से फसल को कैसे बचाएं?` or `Kisan helpline number?`
4. Switch the language at the top: the controls and future replies change.

## How it works

```
Farmer's phone (PWA: Home · My plan · Ask · My farm)
        │  HTTPS
        ▼
 Amazon API Gateway (HTTP API, ap-south-1)
        │  adds a secret origin header
        ▼
 EC2 t3.small ── frontend/local.py: one process running ──────────────────────────────┐
 │  Central system (S1)   monitoring · risk · incidents · plans · resources · delivery │
 │  Conversation worker   understands the message, proposes changes, asks to confirm  │
 │  Agricultural advisor  evidence retrieval (MiniLM + pgvector) + planner            │
 │  PostgreSQL + pgvector (embedded)                                                  │
 └── Qwen2.5 1.5B via llama.cpp server (loopback only)                                │
        │                                                                             │
        ▼                                                                             │
 Amazon CloudWatch: logs, metrics, alarms, dashboard; SSM; AWS Budgets ◄──────────────┘
```

| Component | Folder | What it does |
|---|---|---|
| **Farmer app** | [`frontend/`](frontend/README.md) | An installable PWA in plain JavaScript with a Three.js farm view, available in English, Hindi and Marathi. `local.py` serves it and connects it to the other services. `understand.py` routes chat messages: the exact command parser first, then the fast path, then Qwen. |
| **Central system** | [`central system/`](central%20system/README.md) | FastAPI with PostgreSQL and Alembic migrations. Owns the farm, monitoring, risk, incidents, versioned resources and plans, the ledger and delivery. Only Central can write farm data. |
| **Conversation worker** | [`agent/`](agent/README.md) | Turns events and farmer messages into replies. Validates plans, proposes resource changes and requests confirmation. Can use Bedrock or OpenAI where available; the demo uses the local model and the command parser. |
| **Agricultural advisor** | [`agentic-intelligence/`](README-Member-3.md) | Retrieves reviewed evidence (MiniLM embeddings with pgvector), lets Qwen pick only eligible passages, and uses a deterministic solver to build the plan within the farm's limits. |

**Safety rules built into the code:** a language model only chooses a topic or a piece of evidence. Numbers come from Central's data, plans come from the solver, and every write needs the farmer's confirmation.

## Where AWS fits

| Service | Used for |
|---|---|
| **Amazon EC2** (t3.small, ap-south-1) | Runs the app, the embedded PostgreSQL database and the local Qwen and MiniLM models. Gets 2 GB of swap for headroom. |
| **Amazon API Gateway** (HTTP API) | Public HTTPS front door. Adds a secret header, so requests sent straight to the server are rejected. |
| **Amazon CloudWatch** | App and access logs, memory and disk metrics, an error metric filter, alarms and a dashboard. |
| **AWS Systems Manager** | Shell access through Session Manager and parameter storage, with no open SSH port needed. |
| **AWS IAM** | An instance role with least-privilege access for CloudWatch and SSM. |
| **AWS Budgets** | Cost alerts. The demo runs on AWS credits. |

[`DEPLOY-PLAN.md`](DEPLOY-PLAN.md) has the resource IDs, the deployment steps and the teardown. **Amazon Bedrock** support is built into the worker and the advisor. It isn't enabled because our account is on the AWS Free plan, which doesn't allow Bedrock, so the demo uses the local open models instead.

## Run it locally

You'll need Windows x64, Python 3.12 and Node.js 22. The commands are for PowerShell. On Linux, see `DEPLOY-PLAN.md` for the llama.cpp server set-up.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-phase2.txt
npm ci --prefix frontend/design
npm run build --prefix frontend/design
.\prepare-phase2.ps1                      # optional: downloads about 1.2 GB of pinned, checksum-verified models
.\.venv\Scripts\python.exe -X utf8 frontend/local.py --preview --models
```

Open http://127.0.0.1:4174/. Set `FARMSAATHI_SCENARIO_DATE=today` (or a `YYYY-MM-DD` date) to run the scenario on that day instead of 18 Dec 2026. Leave out `--models` to run without the local models; chat then uses the command parser and the fast path. Each run starts with a fresh database.

## Tests

Continuous integration runs on every push and pull request, using [GitHub Actions](.github/workflows/ci.yml).

```powershell
python -X utf8 -m unittest                                                         # worker + advisor (108)
cd "central system"; python -m pytest -q -p no:cacheprovider tests                 # Central (40)
npm ci --prefix frontend/design; npm run build --prefix frontend/design            # frontend bundle
```

## Limitations and next steps

- **Simulated data:** the weather, farm, costs and agricultural rules are fictional. Operational guidance needs reviewed agronomic evidence and live forecasts.
- **Single demo farmer:** there's one shared login, and the database resets on restart. The next step is per-farmer sign-in and a persistent database (Amazon RDS).
- **Small language model:** Qwen 1.5B handles a limited range of farm questions and can misread ambiguous messages. The app falls back to a help menu rather than guessing.
- **Notifications:** alerts appear in the app's inbox only. Real push notifications (Web Push with VAPID) and SMS are not built yet.
- **Deployment:** deploying is a manual copy and restart. Next would be continuous deployment from `main` (GitHub OIDC with SSM) and Bedrock once the account allows it.

## Team

| | Role |
|---|---|
| **Atharva Dalvi** (Member 1) | Central system: monitoring, risk, plans, resources and delivery |
| **Raj Rane** (Member 2) | Conversation worker and farmer chat |
| **Shiv Patil** (Member 3) | Agricultural advisor, AWS deployment and CI |

## Credits and AI tools

- **Models:** [Qwen2.5-1.5B-Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) (Apache-2.0) and [all-MiniLM-L6-v2](https://huggingface.co/Xenova/all-MiniLM-L6-v2) (Apache-2.0).
- **Software:** [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT), [PostgreSQL](https://www.postgresql.org/), [pgvector](https://github.com/pgvector/pgvector), [pgserver](https://github.com/orm011/pgserver), [FastAPI](https://fastapi.tiangolo.com/), [SQLAlchemy](https://www.sqlalchemy.org/), [Alembic](https://alembic.sqlalchemy.org/), [ONNX Runtime](https://onnxruntime.ai/) and [Three.js](https://threejs.org/).
- **AI tools:** we used AI coding assistants during development, including Claude Code for the AWS deployment, CI and documentation. Every change was reviewed and tested by the team.

## More documentation

- [Deployment plan and AWS resources](DEPLOY-PLAN.md)
- [Frontend and the local demo](frontend/README.md)
- [Central system](central%20system/README.md) and its [integration checklist](central%20system/INTEGRATION.md)
- [Conversation worker developer guide](agent/README.md)
- [Agricultural advisor](README-Member-3.md)
- [Team integration](TEAM-INTEGRATION-README.md) and [handoff](HANDOFF.md)
- Phase logs: [1](PHASE1.md), [2](PHASE2.md), [3](PHASE3.md), [4](PHASE4.md)
