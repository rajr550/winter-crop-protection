# Phase 3 • Grounded publication and farmer conversation

**Scope** — Local integration pilot under integrated-system, branch integration/phase-1 at f7f54b9 plus the local Phase 1–3 changes. No commit or push. [Integration plan](../integration/BACKEND_INTEGRATION_PLAN.md), section 3. The pre-existing central system has its own earlier phase numbering.

## Reproduce on this laptop

Open PowerShell in D:\aws\Winter hacks\integrated-system and run

~~~powershell
.\.venv\Scripts\python.exe -X utf8 verify_phase3.py --all
~~~

The default run executes Phase 3 component checks and nine real-model scenarios. Adding --all includes the Phase 2 real-model run and the earlier regression suites. Adding --component-only skips Phase 3 inference and cannot pass the local model gate. Use the Phase 1 and 2 setup notes for the existing virtual environment, bundled PostgreSQL, pgvector, MiniLM, Qwen and llama.cpp. No model downloads, remote inference or credentials are required during verification.

Look for exit 0, PASS Phase 3 and local_gate true in the new timestamped JSON under .phase3-runs. Each run has a matching folder of synthetic evidence. An interrupted run leaves complete false. A 404 for the other farmer and a 409 during deliberate revocation or closure are expected. Any failed assertion or missing scenario fails the run. The runner starts disposable local databases, controls simulated time, and tears down each case. It does not start a persistent server or frontend.

## What changed

- [x] **S1 central system** — services/central/publication.py and publication.sql add an explicit pilot-1 installation after the shared thread migration and rag_eval. Pilot-only consent, snapshot and plan handling live in api.py, domain.py, plans.py, mutations.py, resources.py, integration.py and incidents.py. Worker identity is tied to the actual outbox event. Consent requires farm ownership. Worker counts survive JSON round trips as integers. The plan PUT and OpenAPI contracts reflect that type.
- [x] **S2A worker** — agent/commands.py, contracts.py, engine.py, planning.py and tools.py handle language, temporary preferences, confirmation, signed snapshot and PUT, references, current-plan reuse and reminder validation. Both evaluation and publish_grounded must be explicitly enabled for this path. A closed incident suppresses a late conflicting write response. Only the resolution event sends the final message.
- [x] **S2B advisor** — intelligence/validation/models.py, retrieval/evaluation.py, retrieval/candidates.py and optimization/{planner,solver}.py extend the snapshot, retain the publication input in the decision audit, use stable work IDs and enforce serial scheduling. The optional pilot-1 snapshot carries the incident, event, expected version, power windows and retired work. Existing v1 tasks carry references. The decision ID resolves to an immutable server record. No client approval flag grants authority.
- [x] **Validation** — S1 locks and reloads the authoritative state, compares the issued task, release manifest, passage digest, language, farm, forecast, assessment, resource version, eligibility and schedule. It checks the live release under the advisory lock shared with the evidence service. Each event and decision can publish only once. Passage revocation or a release switch supersedes affected active work and cancels pending reminders. Historical JSON and charges remain available.
- [x] **Identity** — The SIMULATION-v1 catalogue has rule codes, release hashes and passage versions. Task UUIDs derive from incident, plot and rule. Translation or budget changes preserve identity. The latest scheduled finish per work ID and the progress ledger exclude expired, completed and infeasible work. A task carried forward after completion is historical.
- [x] **Schedule** — One independent intervention per eligible plot. No dependent rule is admitted. Half-open serial intervals end at the displayed deadlines. S2B packs backwards from the earlier of frost onset and the farmer's limit. S1 requires at least one minute before the first start. Setup and travel are added to the larger of rounded area time and powered minutes. S2B conservatively requires continuous verified supply from evaluation through cutoff. S1 rechecks supply across each powered interval. Unknown supply withholds pump work even with energy left.
- [x] **Units** — Decimal calculations round per-plot consumption upward to 0.001 litres, hours or cover acres, price to INR 0.01 and duration to whole minutes. Integer workers are reusable between tasks. Water, electricity, occupied cover and money accumulate. Serial work prevents simultaneous pump use. The solver ranks distinct critical, high and moderate plots before cost with deterministic iteration. Missing essential capacity excludes a choice. Publication reserves no ledger debit. Completion charges once. Cover remains unavailable until separately accounted for.
- [x] **Driver** — central system/test_phase3.py drives actual APIs, queue dispatch, worker processing, signed callbacks and sockets. Component tests substitute model selection. central system/real_phase3.py runs the same journeys with real local embeddings, pgvector retrieval and Qwen selection. It re-hashes the exact stored passage for every published pending task before writing the report. verify_phase3.py records timestamps, source and fixture fingerprints, exits and durations.

## Eleven acceptance observations

| Step | Scenario | Check |
|---|---|---|
| 1 | initial | Two synthetic accounts. A registers a profile and two plots, enables monitoring and supplies balances through authenticated requests. B cannot enable A's monitoring. A complete simulated forecast creates one warning and thread. No initial plan exists. |
| 2 | initial | The warning is visible before the worker consumes FROST_DETECTED. The trace joins event, assessment, decision, release, cited passage, plot, task, resource and plan versions. |
| 3 | initial | First signed PUT compares against 0 and commits v1 at resource v2. Both A clients receive the same PLAN_UPDATED. |
| 4 | hi, en, mr | Separate runs create resource v3 before detection and then make two budget edits. Real revisions reach resource v5 and plan v3 without editing counters. The pending pump task keeps its ID. |
| 5 | hi, en, mr | Preview returns a cited manual alternative. Both original documents remain unchanged. A real failure prompts only for pump_available=false. The separate preference case uses “avoid pump for now” and “reset limits” without an inventory edit. |
| 6 | confirmation | The prompt binds prior and proposed balances, farm, farmer, incident, thread, expiry and version. Structured acceptance or decline goes into shared message history. S1 matches the exact change and consumes a valid approval once. Earlier central tests cover decline, expiry and racing edits. |
| 7 | hi, en, mr | After the signed PATCH there is no active plan. Resources reach v6. Only availability changes. Water stays at 8,000 L. No consumption entry. |
| 8 | hi, en, mr | The confirmation turn requests a fresh selection. The subsequent RESOURCE_UPDATED sees the current plan and produces no second publication. |
| 9 | hi, en, mr | One PUT against v3 produces v4 with no pump dependency. The reply explains removal and includes references. No SQS plan event. Both clients agree. Reconnection recovers history and dashboard. B receives no broadcast or history. |
| 10 | complete, replace_failed | Separate incidents. Completing pump work once leaves 6,800 L, INR 3,970, 3.4 electricity hours and 3 workers. Replay cannot double-charge. Infeasibility charges nothing. One replan retains the failed ID and creates a distinct manual task. |
| 11 | lifecycle, closure | Shift onset, escalate, simulate outage and withdraw with fresh data. UNKNOWN stays open without active work. Fresh LOW closes the same conversation. A separate withdrawal during PUT yields 409, cancels the pending reminder and leaves one terminal reply. |
| R09 | initial, removal | Compare the published passage digest with the passage revoked between selection and actual PUT. The revoked proposal returns 409, leaves no publication and preserves the warning. |

## Failure handling and recovery

- [x] Two concurrent signed writers with expected version 3 produce one v4 and one conflict. A losing turn reloads context and reports changed state. Any further replan uses the current revision. Invalid plot, action, approval field, citation and worker count are rejected before the valid write.
- [x] An injected database error between audit insertion and plan creation rolls back the transaction. Replay succeeds. An injected timeout after a committed PUT retries the same request and yields one publication. Reprocessing the original event directly bypasses FIFO deduplication and produces no duplicate reply.
- [x] S1 owns the reminder clock. It binds the earliest pending task, plan version and expected message sequence. S2A rechecks active follow-up, conversation sequence, due time, plan, task and incident. Tests cover a valid reminder, an obsolete event already queued, and cancellation at closure.
- [x] Power unavailable and two plots with a single worker exercise serial reuse. Revocation after publication hides the active plan. A separate expiry case checks dashboard, plan read and completion rejection.
- **Rollback** — Disable new grounded proposals first. Preserve the confirmed resource change, historical versions, evidence records and consumption. Supersede unsafe active work and cancel pending jobs. Recover outstanding operations by their existing receipts after checking current authority. Never restore pump availability merely to undo a publication. For this disposable exercise, stop the runner and keep the timestamped reports.

## Boundaries

- [ ] Human review of English, Hindi and Marathi remains open. The pilot uses explicit command phrases. Marathi alert text may use the labelled English fallback. Automated checks cover selected inputs, units, state and citations. They do not establish fluency or general free-form understanding.
- [ ] This is a fictional catalogue and weather simulation. The two tomato interventions and trusted supply window are test inputs. Operational sources, reviewer approval, live supply data and field safety validation remain outstanding.
- [ ] Real services run locally with verified in-memory HTTPS, shared PostgreSQL, a Moto FIFO queue and scripted socket clients. The driver supplies the worker clock and dispatch order. Previous loopback TCP interception and PostgreSQL TLS limitations remain. No cloud, deployed queue, mobile interface, production delivery or real farm data was used.


## Test log and handoff • 2026-12-19 UTC

- The original mismatch involved the old fixture catalogue and an integer worker count that round-tripped as a float. Preserving integer type and adding separate evidence-based validation allowed the real proposal to pass while fabricated actions still failed.
- Six initial component cases passed, followed by the lifecycle and closure cases, three transaction failure cases, and three reminder and preference cases. Adding crop-age validation exposed that the database supplies a native date. Normalizing the date fixed the two failing smoke checks. The clean Phase 3 rerun passed all 15 cases including expiry.
- Two additional interactive checks used the same Pilot driver and substitute selector. A signed request that added water_litres=1 to an accepted pump change returned 409 without consuming consent. Dropping the first successful PATCH response forced the same key to be retried. There was one resource event, one version increment and unchanged water. A separate five-minute supply interval allowed only manual work. A one-minute farmer limit produced no additional PUT. These probes are additional observations outside the automated count.
- The real runs used local all-MiniLM-L6-v2 and Qwen2.5-1.5B-Instruct Q4_K_M with file hashes checked by LocalModels. The planner computes quantities. The model selects evidence from retrieved passages. The worker routes explicit commands. The local model has no authority to write balances or invent catalogue actions.
- A second verification step runs without a model or database. In PowerShell from integrated-system, run the following against the retained evidence folder. The script validates identifiers, passage hashes, displayed plot labels, time, cost, water and electricity numerals, state transitions and the R09 cross-run digest.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 audit_phase3.py .phase3-runs\20261219T070936246788Z
~~~

### Final result

**Local Gate 3 passed on fictional evidence.** All eleven scenario steps and R09 were exercised. The [Phase 3 report](.phase3-runs/20261219T070936246788Z.json) records exit 0 for both stages and local_gate true. The independent audit verified **20 cited task instances across nine scenario files**. These include repeated work across versions. Compare [fresh creation](.phase3-runs/20261219T070936246788Z/initial.json), [Hindi checkpoint](.phase3-runs/20261219T070936246788Z/hi.json) and [revocation](.phase3-runs/20261219T070936246788Z/removal.json). The initial passage digest beginning 6e0c454c was revoked before publication in the negative case. S1 returned 409 with zero active plans.

The separate [Phase 2 regression](.phase2-runs/20261219T071100966065Z.json) passed eight tests and real local RAG verification. The nested [Phase 1 regression](.phase1-runs/20261219T071236647115Z.json) passed 4 joint, 107 worker and 38 central tests. Combined with 15 Phase 3 tests this gives **172 automated tests passed**, excluding the real-model journeys and interactive probes. The test stack reported three dependency deprecation warnings involving OpenTelemetry, TestClient and AnyIO. Git whitespace checks passed with a line-ending notice for .gitignore. The remote push URL remains DISABLED. Evidence and models stay local and ignored by Git.

Next handoff is the separate Phase 4 plan. Keep human review, deployment and field approval open. Do not treat the local gate as operational sign-off.
