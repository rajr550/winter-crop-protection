# Frost evidence review for five crops

**For agronomist review only.** All five forecasts and inventories are examples.
The 20 records summarize real documents. The local review tool returns ranked
options, references, missing resources and cautions. An option is a candidate for
discussion. It carries no authorization to issue work or operate equipment.

## Reproduce the five cases

From the repository root on this laptop in PowerShell, run

~~~powershell
$py = ".\.venv\staging\Scripts\python.exe"
& $py -B -X utf8 frost_review.py --case examples/frost_review.json
& $py -B -X utf8 frost_review.py --snapshot examples/combined-request.json
& $py -B -X utf8 frost_review.py --snapshot examples/member3-request.json
& $py -B -X utf8 frost_review.py --audit
& $py -B -X utf8 -m pytest -q tests/member3/check_frost.py
& $py -B -X utf8 -m pytest -q tests/member3
~~~

On a fresh Windows x64 workstation install the Phase 2 environment first.
The setup downloads dependencies and two pinned encoder files. Indexing and
queries then run offline. No AWS credentials, Qwen or paid APIs are needed.

~~~powershell
uv venv --python 3.12 .venv/staging
uv pip install --python .venv/staging/Scripts/python.exe -r requirements-phase2.txt pypdf==7.4.2
.\prepare-phase2.ps1 -EncoderOnly
.\.venv\staging\Scripts\python.exe -B -X utf8 frost_review.py --index --case examples/frost_review.json
~~~

Copy one object from [the cases](../../../examples/frost_review.json) into a new
JSON file to vary stage, cultivar, time window, weather, resources or question.
Use the stage names and resource labels in [the records](frost_records.json).
A resource label means the operator confirms availability for the relevant area.
The field `minimum_c` is a forecast for `before` and an observation for `after`.
The warning is an input from the caller. This tool does not forecast weather.
Options are alternatives, not a schedule to execute together.

## Review a Member 2 request

Use `--snapshot` with a local advisor v1 request. The CLI uses Member 2's
[payload filter](../../../agent/tools.py) for full task history and validates
the [advisor schema](../validation/models.py). It checks matching farm IDs and
the existing forecast window and plot risk logic. It reports each plot separately.
It never allocates the same farm inventory across multiple plots or sends the
request to a remote service. Use fictional or de-identified fixtures for testing.

The combined example contains wheat seedlings and fruiting tomato in Jaipur.
The first plot returns a stage gap. The second retrieves foliage evidence.
Both stay unpublished because the forecast is simulated and no district rule
is approved. In the single tomato example, two acres of cover cannot cover
three acres. Pump availability alone cannot establish irrigation readiness.
The v1 payload lacks monitoring, drainage and other confirmations, so the
current catalogue can return references and withheld reasons with no options.
Use `--case` to study those missing conditions independently. The English
review is internal even when the request asks for Hindi or Marathi.

The worker's signed guidance, optimization and evidence endpoints still accept
only their existing contracts. Never use this report as an API proposal or PWA
message. The Phase 4 simulation release and isolated review index have different
approval rules and database lifecycles.

## Evidence and decisions

| Example | Result observed | Basis and review question |
|---|---|---|
| Tomato, transplant, 0 °C and a warning | Row cover considered. Switching materials to waxed cups changes the result. A −4 °C case is withheld. | [NC State](https://vegetables.ces.ncsu.edu/news/frost-and-freeze-protection-for-vegetable-crops/) discusses labour, heat monitoring and removal. [PAU](https://pau.edu/index.php?DO=viewEventDetail&_act=manageEvent&intID=7196) identifies local vegetable sensitivity and cover materials. Verify fabric and extent. |
| Wheat, jointing, −5 °C observed | Inspection considered for days 3–5 after the freeze. A 2 °C observation excludes it. | [Virginia Tech](https://www.pubs.ext.vt.edu/articles/2026/grains-update-spring-2026.html) describes inspection. [K-State](https://www.sunflower.k-state.edu/agronomy/wheat/freeze_damage.html) gives 24 °F at jointing for two hours. A minimum alone cannot establish that duration. |
| Potato, vegetative, 0 °C and no available labour | Cover withheld. Adding labour restores the option. Stored tubers return no foliage evidence. | The NC State and PAU evidence above concerns plants. The 31–33 °F band is general frost context, with no guaranteed cover rating. |
| Mustard, flowering, warning | Light evening irrigation flagged for assessment only. No water or no confirmed drainage blocks the option. | [IMD](https://mausam.imd.gov.in/mumbai/mcdata/eng_cwave.pdf#page=2) gives general timing. [Sikar](https://mausam.imd.gov.in/Forecast/mcmarq/mcmarq_data/Impact_Based_Forecast_25.12.2025.pdf#page=2) supplies historical stage context. [ICAR](https://epubs.icar.org.in/index.php/IJAgS/article/download/13307/6696#page=12) discusses variability. A field injury threshold and local irrigation rate remain unknown. |
| Grapes, Concord, first leaf, −3.3 °C | Table match at 0.4 m/s and 30 s rotation. At 2.8 mm/h over 0.5 ha, the assumed four hours require 56,000 L. Less water, insufficient flow or unsupported wind blocks the option. | [FAO Table 7.7](https://www.fao.org/4/y7223e/y7223e0d.htm) gives the design rate. Duration is an example, never a stopping time. [Table 4.8](https://www.fao.org/4/y7223e/y7223e0a.htm) reports 30-minute Concord injury estimates. Other cultivars do not inherit them. [Delayed pruning](https://www.fao.org/4/y7223e/y7223e0c.htm) is seasonal only. |

## How to audit and extend

The [source register](frost_sources.json) lists ten source entries, counting FAO
chapters separately. Nine original snapshots are stored locally under
`.phase2-runs/sources`. The older IMD Sikar table was checked in a web copy.
Its direct download returned 404. It remains historical and has no file digest.
The optional audit checks exact file hashes plus short text anchors on relevant
PDF pages and HTML documents. These checks detect changes. They cannot establish
scientific validity or certify a translation. The originals, model weights,
database credentials and generated output stay out of Git.

To repeat the optional audit elsewhere, obtain the same snapshots from the
reviewer or the listed URLs. Use each source key as the filename with .pdf or
.html. Dynamic page content can change hashes. Compare changes to the original
table and footnotes before accepting a new digest. For new evidence review units,
stage, locality, date and exclusions, update the register and records, then
recalculate the catalogue digest from intelligence.ingestion.frost.RELEASE
and update CHECKED in frost_review.py only after review. Rebuild with --index
and run both test commands. No archived chemical treatments are included.

## Integration boundary

The existing local PostgreSQL helper owns a separate persistent cluster under
`.phase2-runs/frost-db`. The frost_review table stores versioned JSON and
384-dimensional MiniLM vectors. Retrieval filters exact crop and stage, ranks
by cosine distance and compares payloads to the pinned catalogue. Eligibility
checks then handle cultivar, phase, warning, inventory and hydraulic limits.
The response is assembled directly from the evidence. The tool never asks a
language model to invent a field rate or replace missing sources.

Local checks such as requiring monitoring, drainage and exact table matches
are conservative software choices. See [field review](REVIEW.md) for approval.
The district agronomist must confirm current applicability, exposure type,
resource estimates, translation and validity. Only signed-off entries belong
in rules.json. The simulation catalogue, production API and worker stay separate.
