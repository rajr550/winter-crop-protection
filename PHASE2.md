# Phase 2 • Grounded recommendations on a laptop

## Scope and handoff

This is a local **SIMULATION** with fictional evidence. The review records are test fixtures. No agricultural action has field approval. S1 continues to determine exposure. S2B can only narrow its own intervention catalogue. High severity alone never grants permission for a task.

- Local folder is D:\aws\Winter hacks\integrated-system. Base f7f54b9a34dcceb981dfb00bcd48b5270141c772 on integration/phase-1, same unpushed working tree as Phase 1. Origin push URL remains DISABLED. Files in the original workspace were left alone.
- [Integration plan](../integration/BACKEND_INTEGRATION_PLAN.md) sections 2.1–2.4 define this phase. [Phase 1](PHASE1.md) describes the shared thread store, simulated farmer identities and existing TLS limitations.
- The user approved free local models only. We downloaded pinned MiniLM, Qwen and the Windows CPU runtime. Model inference runs locally with no Bedrock, cloud model, paid request, remote farm upload or separate model server. RAG here belongs to the advisor. The worker in the acceptance run uses deterministic command routing.
- Phase 2 evaluation uses two isolated disposable PostgreSQL clusters during the worker test, one for central data and one for evidence. Each test has new credentials. The advisor accepts only a server-defined synthetic farm allowlist. There is no public switch to promote a simulation. The harness never runs an external notification sender or publishes an evaluation plan.
- The current development machine has the files in .phase2-models and an installed .venv. Both are ignored by Git. The real runner checks SHA-256 before loading anything and never downloads during testing.

## Run and interpret

In PowerShell from the visible checkout run the full suite.

~~~powershell
Set-Location 'D:\aws\Winter hacks\integrated-system'
.\.venv\Scripts\python.exe -X utf8 verify_phase2.py --all
~~~

The normal run without --all includes eight Phase 2 tests and the real CPU experiment. --component-only is useful for edits but cannot certify RAG. --all also runs the joint Phase 1 gate, the agent suite with its isolated PostgreSQL test and the central suite. The program exits nonzero on a failed child. A missing model, broken dependency, invalid signature or unavailable index is a failure. Do not reinterpret an abstention caused by an outage as a successful positive test.

The final line for a successful normal run is PASS Phase 2 local RAG on fictional evidence only. Model work can take several minutes. Database clusters are stopped on context exit. The aggregate .phase2-runs/<UTC>.json records revision, code and fixture hashes, timings and exit status. A separate timestamped directory contains R01–R05 evidence, release manifests and the revocation list. A partially written summary has complete false. Preserve failed attempts for debugging. The Phase 1 network probe is independent and excluded from --all.

For a new Windows x64 checkout with Python 3.12 and uv installed, run these setup commands once. Use this only for a machine authorized for local downloads. The model files are about 1.15 GB before runtime, cache and dependencies.

~~~powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements-phase2.txt
.\prepare-phase2.ps1
~~~

[Setup script](prepare-phase2.ps1) verifies the pinned archive, executable and model hashes. Sources are [MiniLM](https://huggingface.co/Xenova/all-MiniLM-L6-v2/tree/751bff37182d3f1213fa05d7196b954e230abad9), [Qwen2.5 1.5B Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9) and [llama.cpp b13494](https://github.com/ggml-org/llama.cpp/releases/tag/b13494). The Python llama-cpp wheel raised a Windows illegal-instruction error and was removed. The working implementation calls the checksum-verified CPU completion binary with offline mode, four threads, a 4,096-token context, temperature zero, seed 42, 180 output tokens and a constrained JSON grammar. Only the exact CLI end marker is stripped before strict JSON parsing. The Python tokenizers dependency was pinned to 0.21.4 for its encoding interface. [Dependency freeze](requirements-phase2.txt) covers the joint environment.

## Completed checkpoints

### 2.1 • Isolated evidence

- [x] S1 exposure rules were kept separate from intervention review. [Fictional register](agentic-intelligence/shared/mock_data/rag-review.json) contains two passages for one tomato action, another tomato action, a wheat action, an irrelevant text and a contradiction. The scope is Jaipur, Rajasthan, Tomato Fruiting and Wheat Vegetative. Simulated numerical and translation reviewers are labels in test data only.
- [x] Exact register content is pinned. Issuer, source, title, section, permanent simulation identifier, permissions, version, validity, review metadata, action translations, limits, rates, equipment and exclusions belong to the register. Incomplete, altered, unregistered, withdrawn, expired and contradictory material is withheld. Negative controls cannot enter a release. The test of model rejection uses a separate temporary quarantine table.
- [x] The pilot does not send chat, credentials, personal IDs, plot IDs, exact coordinates or resource identities to either model. The embedding query uses controlled topic text, eligible crop-stage scope, district and state, signals, temperature range and action. Generation receives only structured context and the approved candidate passages. Generated prose never sets actions, quantities or translations.

### 2.2 • Versioned release and revocation

- [x] [Migration](agentic-intelligence/intelligence/retrieval/release.sql) creates the separate rag_eval namespace, immutable release rows, versioned passages, one active pointer, append-only revocations and decisions. [Installer](agentic-intelligence/intelligence/retrieval/releases.py) creates distinct rag_index and rag_reader logins. Runtime reads the index and can append decisions only. It cannot edit the catalogue. Bootstrap is limited to the disposable local cluster.
- [x] Release identity covers the entire versioned manifest, rule bindings, content hashes, vector hashes, source versions, embedding and generation identities and dimensions. UTF-8 excerpts are limited to 2,400 characters. MiniLM mean pooling and normalization produce 384-dimensional vectors. Empty, nonfinite, zero and malformed vectors fail. Queries and indexing share the same encoder. Long inputs fail instead of truncating.
- [x] Indexing stages and reads back exact contents in a transaction, verifies every hash, model, dimension, source version and vector, exercises self-distance, then promotes atomically. Repeated identical indexing preserves the release identity. Promotion and revocation are serialized against final decision checks. Revoked hashes are excluded in SQL and cannot be promoted back into service. Historical releases remain available for audit within the database lifetime.
- [x] Search uses exact cosine distance over authorized hashes of the current release and model, with hash tie-break ordering. Each rule keeps its nearest permitted passage. Score, rank, source version, model input hash per candidate, selected bindings, solver input IDs, decision ID and task citations are captured. Exported evidence omits the farm, assessment, request identity, full task payload and raw credentials. The trusted database record includes the assessment and resource version during the run.

### 2.3 • Signed decision workflow

- [x] [S1 gateway](central%20system/services/central/api.py) exposes worker-only GET /internal/v1/incidents/{incident_id}/advisor-snapshot when the integration worker key is enabled. The request uses the stored event and identity checks from Phase 1. S1 reads current risk, weather, open incident, revision, affected farm, plots, balances, latest plan and consumed amounts under one repeatable-read transaction. Balances already reflect consumed resources. Never subtract them twice.
- [x] [S2A](agent/engine.py) uses the signed snapshot in evaluation mode and rechecks it around advisor work. The [adapter](agent/tools.py) sends the reduced snapshot to signed guidance or optimize routes. Worker tests use S1's 24-hour simulation replay, not the old short fixture. The current simulation clock is 18 December 2026, 18:00 IST. TLS and token validity use wall time. Cached results bind to the input hash, operation, release and validity window.
- [x] [Advisor API](agentic-intelligence/intelligence/api.py) selects evaluation server-side. The ordinary fast simulation remains available for old component tests only. /readyz is separate from /healthz and refuses unconfigured operational advice. The operational API with no approved rules yields no proposal. The evaluation instance requires an active release. Scope, weather freshness, hourly holes, source mode, crop stage, validity, prerequisites and equipment are checked before eligible candidates enter retrieval.
- [x] [Grounding](agentic-intelligence/intelligence/retrieval/grounding.py) limits the request to 12 distinct candidates and 6,000 characters. [Local models](agentic-intelligence/intelligence/retrieval/local_models.py) apply a further 512-token embedding limit, a 75-second generation deadline and 32 generations per model instance. The evaluation decision deadline is 90 seconds. The existing service adapter retries transient faults at most three times. Selection can be empty. Unknown IDs, malformed responses or duplicates fail closed.
- [x] [Decision service](agentic-intelligence/intelligence/retrieval/evaluation.py) links the solver to selected rule codes and the exact excerpt. [Proposal schema](agentic-intelligence/shared/schemas/proposal.schema.json) adds an optional grounding object for v1 compatibility. The evaluation worker requires it. The server checks submitted tasks against the original decision, and S2A verifies cited advice using signed POST /internal/v1/evidence. Expired, revoked, superseded or input-changed evidence is historical and supplies no fresh explanation. Replaying a completed identical request reuses the decision only while still valid.
- [x] Positive evaluation replies use reviewed fixture templates and carry SIMULATION provenance. No proposal PUT or reminder scheduling is performed for a newly evaluated action. The worker test writes its isolated local reply but runs no farmer callback sender.

### 2.4 • Acceptance evidence

[Fault and integration tests](central%20system/test_phase2.py) and [real-model runner](central%20system/real_phase2.py) exercise different claims. A deterministic model double exercises edge cases. It does not supply the real-model pass.

| Check | Experiment and observed result |
|---|---|
| R01 | Cold MiniLM index and query, pgvector ranking, Qwen selection, solver and signed worker. Tomato pump fixture selected with passage c01ce59c… and a bound decision. |
| R02 | Same inputs, revoke the only passage. No proposal, no stale positive replay. Previous citation becomes historical. Promotion of the revoked original fails. |
| R03 | Same inputs, publish only the alternative. Tomato manual fixture selected with passage d9255ab2… and a different action. |
| R04 | Two passages for the same rule. Water ranked c01ce59c… first and equipment ranked 6e0c454c… first. Model input and final citation changed together. |
| R05 | Quarantined distractor and contradiction were retrieved in PostgreSQL. Qwen returned an empty selection for both. Forced-empty selection also yields no task. |
| R06 | Changed excerpt, object version, model binding, task and unsupported selection rejected. Runtime DELETE is denied. |
| R07 | Missing index, embedding failure, generation timeout and advisor connection failure with bounded retries exercised. Central inbox exists before worker processing. |
| R08 | Wrong district and stage, stale and future forecasts, missing hours, altered documents, injected instructions and unauthorized farm rejected. Boundary checks also cover excessive candidates, query size and revocation during generation. |
| R09 | Reserved for Phase 3. No central publication or publication-time revocation claim. |

## Open items and rollback

- The local experiment is separate from the AWS path. There is no live Titan, S3, Bedrock or hosted PostgreSQL claim. Do not set remote credentials or allow paid calls for this run. A separate deployment would need approved rights, source reviewers, agronomic validation, translation review, operational catalogue, database TLS and provider-specific testing.
- The Phase 1 network limitations remain. In-process TLS verifies certificates over memory buffers. Ordinary loopback TCP was intercepted by Norton, and the bundled PostgreSQL server uses SCRAM on laptop loopback with TLS off. No endpoint protection settings were changed.
- The test database is disposable. Reports and manifests persist locally, while a persistent hosted audit store and outstanding published-task withdrawal remain future work. Existing field rules are empty. No frontend, delivery or production integration sign-off is implied.
- Stop the evaluation process to disable this path. Keep S1 alerts and history running independently. Never substitute the fast simulation for operational grounding. Restore only a verified release whose hashes have not been revoked. Use a fresh isolated cluster for a clean experiment. Keep the previous evidence directory unchanged.


## Final verified run • 2026-12-19 UTC

**Gate 2 passed for local RAG on synthetic evaluation records.** The final --all run exited 0. [Aggregate report](.phase2-runs/20261219T064830088947Z.json), [model evidence](.phase2-runs/20261219T064901357586Z) and [regression report](.phase1-runs/20261219T064933154505Z.json) are local and ignored by Git. The reports include test timings and source fingerprints. No authenticated TCP or cloud readiness is inferred from the offline run.

- Eight Phase 2 tests, four joint Phase 1 tests, 107 worker/advisor tests and 38 central tests passed. Total 157, plus the separate real-model experiment. No skipped database test. Three dependency deprecation warnings appeared in the Phase 2 tests, concerning the FastAPI/Starlette test stack. Ruff, dependency compatibility and git diff whitespace checks passed.
- R01, R02 and R03 share the same input digest. In R04 the water passage won 0.5836 to 0.4260 for water and the equipment passage won 0.5788 to 0.2987 for equipment. R05 returned empty IDs for both negative controls. A second check of all six exported decision records matched each nonempty citation to its model input, selected rule, release version and exact register text hash.
- Earlier development runs exposed a CPU wheel failure and a trailing completion marker that caused JSON rejection. The verified llama.cpp Windows CPU binary and explicit terminal-marker handling resolved both. A final direct-call guard and test prevent an ungrounded operational solver call even outside the API. The legacy component simulation is the only explicit fast path.
- The evaluation test harness creates and tears down the local services. No continuously running deployment was installed. For the next developer, start at Phase 3 and preserve R09 as the publication gate. Recheck the current S1 assessment, ledger, source release and revocation state at PUT before a real proposal can be accepted.
