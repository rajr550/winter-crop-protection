# Phase 4 • Unified backend recovery and handoff

Local simulation in integrated-system. GitHub push disabled. [Plan](../integration/BACKEND_INTEGRATION_PLAN.md) section 4.

- [x] Inspect earlier gates, sign-off criteria, startup, permissions and pending work.
- [x] Cold start, independent readiness, two consumers, opt-in and withdrawal.
- [x] Timeline, recovery and failures F01–F12.
- [x] Two clean passes and one recovery pass including earlier gates.
- [x] Evidence, measured observations, frontend contract and release decision.
- [ ] External AWS, device and agricultural acceptance require separate clearance.

Local observation budgets fixed before the runs. Flag inbox above 5 seconds, first worker response above 120 seconds and model selection above 90 seconds. These are diagnostic thresholds for the synthetic laptop exercise. No production latency target or cost projection.

## Implementation journal • 19 December 2026 UTC

The test clock starts on 18 December 2026 at 18:00 IST. The computer clock governs JWTs, TLS, database leases, tickets and stopwatch measurements. The injected clock governs the forecast, tasks, consent closure, reminders and evidence. UTC timestamps in payloads preserve their offsets. The first simulated hazard window is 02:00 to 06:00 IST the next day. The risk threshold and every intervention are fictional.

### Local code and data ownership

- [x] S1 owns farmer identity, farm, monitoring, risk, incident, balance, ledger, delivery and active version. The pilot-only DELETE on /api/v1/farms/{farm_id}/monitoring-consent in central system/services/central/api.py shares the authenticated owner lock and operation receipts. It closes an open session with reason CONSENT_WITHDRAWN, clears its current assessment and forecast, invalidates active work, cancels reminders and fences queued incident rows. It never announces weather clearance. Previous history and notifications remain accessible. Repeating a request with the same key is safe. In-flight external sends cannot be recalled.
- [x] A new opt-in uses the existing fresh area forecast without advancing a future fetch deadline. Farm registration checks the exact synthetic Jaipur location. No subscription is needed. S1 continues to support /health/live separately from /health/ready. A model failure cannot take away an inbox warning.
- [x] services/central/gateway.py clears stale connection registrations at startup when one grounded pilot owns the registry, including deterministic runs with background senders disabled. services/central/delivery.py suppresses delayed withdrawals when another threat has opened on the same farm and hazard. The original provider receipt, inbox and acknowledgement remain separate.
- [x] S2A workers share the thread sequence and effects through two independent Store connections. The local driver alternates real worker.poll calls with visibility management and worker.flush callbacks. It deliberately controls timing. This is not an ECS scaling or throughput test. No demonstration recorder competes with the queue or gateway.
- [x] S2B uses MiniLM-L6-v2, pgvector, Qwen2.5-1.5B-Instruct Q4_K_M and the reviewed-for-simulation subset of rag-review.json. Three passages, two independent tomato rules, one pinned release. The model selects only eligible evidence. The deterministic solver and independent S1 validator retain authority over planning and publication. agentic-intelligence/intelligence/retrieval/evaluation.py now measures embedding plus vector search separately from model selection. The stored hash and exact passage are rechecked at export.
- [x] central system/phase4.py drives two synthetic accounts and two connected A clients. It uses Phase 3's actual pump sequence, includes a control farmer B and calls the real APIs and database. Phase 4 starts with synthetic identity records only. Monitoring enrolment and the first signed balance writes precede HIGH. A trusted test supply interval is installed separately.
- [x] The driver starts one disposable PostgreSQL cluster, migrations, evidence, the local FIFO and review queue, then S1 and onboarding. S2B is started after registration so its allowlist contains the server-assigned synthetic farm ID. Before any alert, the advisor checks /healthz and /readyz, both worker stores connect and the senders are bound. S1 and S2B use verified in-memory HTTPS clients. A single gateway uses http://localhost:5173 as socket origin. The queue is emulated in us-east-1. No real browser server or fixed port is left running.
- [x] For F01 the driver closes both workers and the advisor before HIGH. Qwen launches only for requests. No model result or pre-existing plan is available when the warning is read. After the inbox and a local push attempt, the worker and advisor are restarted. One original thread continues through the confirmed pump change, shifted forecast and withdrawal. A separate new threat gets a new incident.
- [x] A custom-format pg_dump captures the second incident after completion and before socket dispatch, including three connected clients. The services close. pg_restore loads an empty database in the same disposable cluster with the same isolated roles. Migration versions and catalogue release are checked, the registry is cleared, and signed history, balances and plan must match the snapshot. The pending socket revision is delivered after reconnect. Replaying the completion receipt leaves the ledger at one. The snapshot, credentials and databases are temporary. This proves logical recovery within the local cluster. Cross-host disaster recovery and key rotation still need separate testing.

### Execution notes and changes made during testing

1. The first controlled pump run returned v4. The first longer rehearsal restored successfully but failed its final delayed push assertion. The old closed incident still had a matching revision. Subscription lookup now checks for newer threats in addition to the original revision and account. The continuous scenario then passed with real local models. Only the new incident's push was eligible.
2. Two area, lease and queue tests passed. Two gateway and concurrency tests passed. Three evidence, revalidation and push tests passed. The first combined run returned seven passes and one failed assertion. The denied model test expected a single invocation. It actually encountered three attempts under the existing 503 retry policy. No proposal was published. The test now explicitly expects the three bounded attempts and checks that removing all passages causes no further model call. Original failure kept in .phase4-runs/initial-denial-check.log.
3. Cold run 1 recorded the warning at 0.125 s and the first signed response at 7.531 s. Cold run 2 recorded 0.109 s and 7.047 s. Both completed eight model selections and seven published task instances each. The two consumers handled seven and six events. Timing values are local observations on this machine under concurrent regression load. Diagnostics for search, outbox age, queue delay and exported frontend examples were added after the first successful journey. No backfilled values are used.
4. The earlier gate regression command is verify_phase3.py --all. Its first pass completed with 15 publication tests, 8 retrieval tests, 4 joint contract tests, 107 worker tests and 38 central tests. The nested real-model scenarios and the separate audit of 20 task instances passed. Subsequent pass records are recorded at the end of this log.

## Failure matrix and acceptance observations

| ID | Injection and implementation | Required evidence |
|---|---|---|
| F01 | Shut down worker connections and advisor before HIGH, deny inference, revoke all passages | Persisted warning and independent push attempt before model output. No advice from unavailable or empty evidence. |
| F02 | Delay A's first send and enqueue another A event and B's warning | B advances through the second consumer. A cannot overtake. Retry preserves event and body. The failed send stays in the outbox. |
| F03 | Drop queue deletion after effect commit, replace consumers and reset visibility | One task, receipt and callback outbox row. One plan revision and zero debits. |
| F04 | Malformed FIFO message, three receives then redrive | One review-queue entry, no domain effect. A normal later message succeeds. Quarantine is deliberate. Review origin, schema, farmer, live version, receipt and evidence before any authorized replay. Never repair a poison body in place. |
| F05 | Abandon a weather lease and stop after one farm review | Old lease cannot overwrite the successor. Remaining farms and a late registration reuse one forecast. Unsupported crops receive regional context without invented tasks. |
| F06 | Lose acknowledgement, restart the gateway, replay the message and miss 52 user turns on another client | Same first sequence and ID, pages of 50 and 2, no gaps, active plan retained. B cannot read or post. |
| F07 | Wrong origin, ticket reuse, expired or wrong issuer, wrong path, altered signed delivery | Safe denials, no duplicate effect. Synthetic IDs only. |
| F08 | Two sockets accept the same prompt concurrently. Two task completions race. Earlier test races plan writers. | One approval, one resource event, one debit, one winning plan revision. Conflicts or replay on the other requests. |
| F09 | Unchanged forecast, future bulletin, cancellation, repeated incomplete feed and stale state | One initial notice. No future bulletin admitted. Cancellation alone cannot close a frost incident. UNKNOWN stays open without current instructions. |
| F10 | Shift assessment between selection and PUT. Earlier gates revoke during generation and before PUT. | 409 on obsolete proposal. Fresh event reads current input before successful publication. |
| F11 | No permission, provider timeout, HTTP 410 and delayed push across incidents | Inbox survives. Provider timeout remains retryable, invalid endpoint disabled by the original delivery suite, obsolete sends suppressed. Consent withdrawal prevents later dispatch. |
| F12 | Restore a logical snapshot and restart services | Compatible migrations, matching evidence, no stale connection ownership, ledger 1 → 1, pending revision delivered. |

## Reproduce and handoff

Open PowerShell in `D:\aws\Winter hacks\integrated-system` and run the full 3-pass matrix (`cold1`, `cold2`, `restart`), or omit `--all` for a single demonstration pass:

~~~powershell
.\.venv\Scripts\python.exe -X utf8 verify_phase4.py --all
~~~

To regenerate the static frontend handoff bundle ([phase4-handoff](phase4-handoff)) from a verified `cold1` run folder:

~~~powershell
.\.venv\Scripts\python.exe -X utf8 handoff_phase4.py .phase4-runs\<UTC>\cold1
~~~

Look for exit `0`, `PASS local matrix`, `"complete": true`, `"full": true`, `"budget_flags": []` and zero skipped tests in `.phase4-runs\<UTC>\summary.json`.

## Final verified run • 2026-12-19 UTC

**Local Gate 4 passed on fictional `SIMULATION-v1` evidence only.** The final `verify_phase4.py --all` run exited `0` in ~20m46s. See [summary.json](.phase4-runs/20261219T080524562233Z/summary.json) (`source` fingerprint `24e281a55c535f878b9280aeede0a5a1413e9d593c207c1bfb07fb1d37ef3963`, `"complete": true`, `"full": true`). All `.phase4-runs` folders are local and ignored by Git.

| Pass | Demo time | Inbox (s) | First reply (s) | Generations | Consumers | Cited tasks | Fault tests | Nested regression | Skipped |
|---|---|---|---|---|---|---|---|---|---|
| `cold1` | 40.67 s | 0.031 | 4.328 | 8 | `[7, 6]` | 7 | `8 passed` (41.33 s) | `172` tests + `20` citations (331.22 s) | 0 |
| `cold2` | 39.53 s | 0.047 | 4.469 | 8 | `[7, 6]` | 7 | `8 passed` (42.41 s) | `172` tests + `20` citations (328.28 s) | 0 |
| `restart` | 40.26 s | 0.032 | 4.594 | 8 | `[7, 6]` | 7 | `8 passed` (42.77 s) | `172` tests + `20` citations (336.95 s) | 0 |

- **Stability fix applied before the final matrix:** An earlier `cold2 faults` run exposed a Moto SQS emulator sub-millisecond race in `central system/test_phase4.py` (`test_f03_f04_redelivery_and_quarantine`), where Moto checks `unix_time_millis() > visible_at` strictly on `VisibilityTimeout=0`. Adding a 20 ms pause before zero-visibility `worker.poll` calls resolved the race (`5/5` standalone passes before the full matrix, then `8/8` across all three matrix passes).
- **Measured laptop observations and handoff bundle:** [handoff_phase4.py](handoff_phase4.py) regenerated [phase4-handoff](phase4-handoff) (`openapi.json`, `examples.json`, `evidence.json`, `checksums.json`, `replay.html`) from `.phase4-runs/20261219T080524562233Z/cold1`. Observed ranges in [evidence.json](phase4-handoff/evidence.json): retrieval `0.031–0.047 s`, Qwen selection `2.875–4.266 s`, outbox age `0.007–7.150 s`, queue age `0.003–0.004 s`, `budget_flags: []`, and `pg_dump`/`pg_restore` recovery (`ledger_before: 1`, `ledger_after: 1`, `stale_connections_removed: 3`, `pending_socket_recovered: true`).
- **Repository hygiene:** `git diff --check` exited `0` (with the existing `.gitignore` LF/CRLF notice). `ruff check` passed with zero errors on `verify_phase4.py`, `central system/phase4.py` and `central system/test_phase4.py` (pre-existing `I001`/`E402` import-order notices remain in `handoff_phase4.py`, `agentic-intelligence` and `tests/member3`). The `origin` push URL remains `DISABLED`.
- **Release decision and open external boundaries:** Local offline backend integration (Gates 1–4) is complete and verified on this laptop using synthetic identities, in-memory TLS, Moto SQS FIFO, bundled PostgreSQL and fictional `SIMULATION-v1` fixtures. **Operational / cloud release remains blocked** pending: (1) TCP HTTPS verification on a clean host without Norton loopback interception (`verify_phase1.py --tcp`) and TLS-enabled PostgreSQL (`sslmode=verify-full`), (2) human-reviewed operational agronomic rules (`agentic-intelligence/intelligence/knowledge_base/rules.json` is empty), (3) live AWS verification (SQS FIFO, RDS pgvector, S3, Titan Embeddings, Bedrock Nova, ECS Fargate under [infra](infra)), and (4) S3 frontend integration and device push acceptance.

