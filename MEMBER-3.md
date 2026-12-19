# Member 3 · Agricultural guidance and planning
**Owner** Shivpatil-byte | **First milestone** A working frost advisory service that Member 2 can call locally.

Member 1 monitors weather, assesses each plot, owns the farm records and sends alerts. Member 2 handles farmer conversations, Bedrock tool calls, approvals, final plan selection and follow-ups. Your service answers two questions. Which actions have evidence for this crop at this stage and location? Which of those actions can this farmer complete in time with the resources available?

## 1. Build two read-only APIs
Create an independent service in `advisor/`. Python, FastAPI, Pydantic and a local SQLite evidence catalogue are suggested. Choose a different stack if it meets the same contract. No paid infrastructure or separate LLM is required for the first milestone.

| Member 2 tool | Your POST endpoint | Output |
|---|---|---|
| search_guidance | /internal/v1/guidance | Supported candidate tasks with reasons and evidence for the requested topic |
| optimize_resources | /internal/v1/optimize | Feasible pending tasks grouped into one or more proposals with total cost and remaining risks |

Use the attached examples and HANDOFF.md as the integration contract. Support general, timing, equipment, water, covers and priority topics. Match farm IDs across the request and token. Validate inputs and make retries safe. Never write to farmer records, send alerts, publish plans or schedule jobs. Apply this even when preview is false.

- Return the standard success, data and error envelope. The data field holds a proposal or an object with an options array containing 1–20 proposals. Validate each proposal against examples/proposal.schema.json.
- If nothing is supported or feasible, return `{"success":true,"data":null,"error":null}`. Keep service errors distinct from valid empty results.
- Verify the 60-second HS256 Bearer token exactly as specified in HANDOFF.md and agent/tools.py, including audience advisor, issuer and subject crop-agent-v1, method, path, farm and timestamps. Reject missing, expired, mismatched or incorrectly signed tokens. Use a separate shared signing secret of at least 32 random bytes. Exchange it securely outside Git. Provide the HTTPS origin for ADVISOR_URL.
- Use the supplied structured data. No raw farmer messages, names or precise coordinates are needed.

## 2. Build a reviewed evidence catalogue
- Agree on the first supported districts, crops and stages with Member 1. The Jaipur wheat and tomato examples are synthetic test cases. Document actual coverage and gaps.
- Find authoritative, locally applicable sources such as agricultural university publications, ICAR advisories and district agrometeorological bulletins. Record the document title, URL or identifier, date, page or section, exact scope, relevant conditions and reviewer decision. Maintain the review record internally. Never mark an unreviewed item as reviewed.
- For each action encode applicable crop, stage, location, weather limits, unsuitable conditions, duration, equipment, labour, water, electricity, cover area, costs and timing. Track units and the basis for estimates. Keep missing values distinct from zero.
- Retrieve only matching reviewed guidance. Keep references traceable through the source field. Never use SIMULATION ONLY examples as agricultural evidence. Exclude unsupported cases. If using semantic retrieval or an LLM, verify matches against explicit rules.

## 3. Generate and revise plans
- Read plots, area, crop, variety, stage, sowing date, soil, location, risk, forecast, resources, constraints, change_codes and previous_tasks. Use Member 1's assessment. Withhold recommendations when essential evidence or weather is missing or stale.
- Calculate combined resource requirements across plots. Respect available litres, pump status, worker count, electricity hours, cover acres and total INR budget. Check task duration, travel or setup where applicable, dependencies and equipment conflicts. Never allocate the same capacity twice.
- Use future timezone-aware deadlines within the risk window's end and any earlier finish_by limit. Account for earlier frost onset or changed temperatures. Recheck suitability after new weather or resource reports.
- Respect excluded equipment, including tractor, sprayer, heater, generator and irrigation_line. Declare equipment on references, including an empty list where appropriate. Declare pump dependency in required_resources too.
- Respect cost_below_inr strictly. Provide a known total when budget or cost constraints apply. Avoid rejected, failed, missed and infeasible actions on their original plots even when reworded. Replace expired work with new feasible tasks and new IDs. Never repeat completed work.
- Preserve stable UUIDs for unchanged tasks. Return only PENDING tasks, at most 50 per proposal, with unique priorities, reasons and resource quantities. Use the exact field names and permitted values in the schema. Each task must have 1–10 reviewed references matching the action, district, state, crop and growth stage.
- Explain uncovered plots, constraints and remaining risks. Member 2 compares distinct critical plots covered, then high, then moderate, then lower cost. You rank individual tasks within each proposal and explain the order.
- Return action, reason and remaining risks in en, hi or mr as requested. Hinglish requests reach you as hi. Preserve meaning, quantities and source links across translations.

## 4. Acceptance tests
| Scenario | Expected result |
|---|---|
| Two plots compete for scarce resources | Feasible allocations, priority reasons and uncovered risks |
| Pump unavailable and only 1,000 L left | No pump-dependent action or excess water use |
| Farmer requests a cheaper plan | Strictly lower known cost or null |
| Earlier onset, short deadline or broken equipment | Recalculate timing and exclude unavailable equipment |
| Completed, failed, expired or rejected task | Preserve history, avoid repeating work and never reuse expired IDs |
| Missing district evidence, stale weather or no feasible option | No invented action or source |
| Preview, repeat request or duplicate delivery | No writes or alerts, stable IDs for unchanged work |
| English, Hindi and Marathi | Equivalent evidence and quantities, correctly localized output |
| Wrong token, path or farm | Request rejected |
| Joint test with Member 2 | Worker accepts actual JSON, explains the plan and revises it after confirmation |

Example dates expire. From the project root run `python -X utf8 -m agent.examples` to regenerate synthetic cases locally. Use a controlled test clock or refreshed dates for deadline tests. Keep test fixtures separate from reviewed records.

## 5. Submit
- Service source, pinned dependencies, startup command, sample configuration with no secrets, and an API test command for each route.
- Reviewed catalogue with provenance and coverage notes, plus clearly labelled synthetic test fixtures.
- Automated tests and example outputs for the scenarios above. Include a test that passes your proposals through Member 2's validation and selection code.
- README with setup, limitations, and a joint integration checklist. Share the branch and test results with the team. Coordinate a secure signing key and test URL with Member 2.
- Optional later AWS deployment should be coordinated with the team before provisioning. The current milestone can run locally.
