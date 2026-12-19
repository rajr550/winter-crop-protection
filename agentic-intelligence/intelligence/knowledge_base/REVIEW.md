# Field evidence review

See the [five-crop evidence register and review results](FROST.md) for the separate
research catalogue. Its content hash records a documentary check only.

## Current decision

The [IMD Meteorological Centre Jaipur bulletin of 25 December 2025](https://mausam.imd.gov.in/Forecast/mcmarq/mcmarq_data/Impact_Based_Forecast_25.12.2025.pdf#page=2) covers **Sikar** in section 1. The issuing office's city does not establish district applicability. Its cold-wave table discusses wheat at tillering and young vegetable plants including tomato. The supplied Jaipur examples concern wheat seedlings and fruiting tomatoes. The bulletin also predates these incidents. The [recorded review](source-review.json) excludes it from operational use.

The two Jaipur crops, three actions per crop, parameters, dates and estimates in shared/mock_data are fictional. Their wire references carry the reviewed flag only inside isolated tests for compatibility with the worker. No test decision can be loaded as an approved rule. No agronomist has signed off on the catalogue.

## Admit an action

1. Obtain a current district advisory or applicable university or ICAR guidance. Check the issuing organization and primary document directly. Record the exact title, HTTPS source with page anchor if possible, section, publication date, applicable period, district, state, crop, stage, conditions and exclusions. Record rejections and unresolved gaps in the source register. Do not treat a forecast alone as evidence of a crop intervention.
2. Have a qualified local reviewer confirm the action, translations, evidence limits and validity. Verify setup and travel time per plot and work minutes, litres, power hours, cover acres and INR **per acre** with a documented local basis. Workers are headcount per action. A zero must be supported. Missing estimates or a condition the service cannot represent keep the action out of the approved list. Required prerequisite chains are currently withheld.
3. Create an entry in [rules.json](rules.json) following the [rule schema](../../shared/schemas/advisor-rule.schema.json). Use a stable unique code, all three action translations, historical aliases, equipment and topic arrays, allowed and required S1 signals, temperature limits for the current and forecast samples, reviewer identity, review date and basis for every estimate. Approval is a human decision recorded in version control. The loader checks structure and dates, and trusts that review. It cannot authenticate the scientific content of a URL.
4. Run `python -B -X utf8 -m intelligence.ingestion.catalogue` from agentic-intelligence. Test both positive and nearby negative cases with the approved location, temperature range and stage. Require a second review of the diff, restart the service, then confirm the returned source, translations, quantities, costs and deadlines with Member 2. Withdraw expired or superseded records. Never promote simulation files or connect the test harness to real farmers.
