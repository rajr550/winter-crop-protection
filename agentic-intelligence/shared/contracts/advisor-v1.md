# Advisor v1 internal contract

The worker sends one JSON snapshot per POST. Use a UUID Idempotency-Key and a Bearer HS256 token. The 60-second claims bind iss and sub to crop-agent-v1, aud to advisor, method to POST, path to the exact route, and farm_id to resources, risk and weather. No query string. Use a separate random key with at least 32 bytes of entropy.

| Route | Mode | Semantics |
| --- | --- | --- |
| /internal/v1/guidance | guidance | Filter by requested topic and return feasible guidance |
| /internal/v1/optimize | plan | Consider all supported actions against the current snapshot |

Both routes return the best single [proposal](../schemas/proposal.schema.json) inside data. Success always has success=true and error=null. An empty result has data=null. A failure has success=false, data=null and an error containing code, message, request_id and retryable. Invalid JSON or missing operation ID gives 400, invalid JWT 401, farm mismatch 403, changed operation 409, invalid fields 422 and exhausted solver capacity 503.

Use the [request schema](../schemas/advisor-request.schema.json) and [example](../mock_data/combined-request.json). Weather and risk may include S1 extensions. Use offset timestamps and canonical UUIDs. Keep previews read-only. When changing the body, generate a fresh operation ID. The last 4,096 fingerprints are held per process and route-scoped to the farm. Matching retries recompute against the current clock as permitted for these read-only calls by HANDOFF.md. Restarting or scaling the service clears or partitions this cache. No durable deduplication guarantee.

A pending task keeps its ID for the same exact text and plot. The worker treats a translation as changed text. Feedback blocks the whole action family using aliases across translations. Unknown nonpending history blocks the plot conservatively. Supply every expired task in previous_tasks as well as expired_task_ids so the service can identify the old action. S1 and the worker retain history, check freshness at commit and handle any publication, translation of dialogue, confirmation or follow-up.
