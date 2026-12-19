import json
from datetime import timedelta
from time import monotonic

from jsonschema import Draft202012Validator, FormatChecker

from ..ingestion.catalogue import SHARED
from ..retrieval.candidates import candidates
from ..vulnerability.scope import LEVELS, window
from .solver import FIELDS, solve

SCHEMA = Draft202012Validator(
    json.loads((SHARED / "schemas/proposal.schema.json").read_text(encoding="utf8")),
    format_checker=FormatChecker(),
)
COPY = {
    "en": (
        ["critical", "high", "moderate"],
        "#{n}: {level} frost risk. Higher risk first, then plot ID for ties. Allow {m} min including setup and travel.",
        "Plot {p}: no eligible action fits the evidence, history, time or resource limits. Consult the local KVK.",
        "Finish in order before frost. Protection is uncertain even after completion.",
    ),
    "hi": (
        ["अति गंभीर", "उच्च", "मध्यम"],
        "#{n}: पाले का {level} जोखिम। अधिक जोखिम पहले, बराबरी पर भूखंड आईडी के क्रम में। तैयारी और आने-जाने सहित {m} मिनट रखें।",
        "भूखंड {p}: प्रमाण, पिछले काम, समय या संसाधनों की सीमा में कोई उपयुक्त कार्य नहीं। स्थानीय कृषि विज्ञान केंद्र से पूछें।",
        "पाला पड़ने से पहले इसी क्रम में काम पूरा करें। फिर भी नुकसान हो सकता है।",
    ),
    "mr": (
        ["अतिगंभीर", "उच्च", "मध्यम"],
        "#{n}: दव गोठण्याचा {level} धोका. अधिक धोका प्रथम, समान असल्यास भूखंड आयडीनुसार क्रम. तयारी व प्रवासासह {m} मिनिटे राखा.",
        "भूखंड {p}: पुरावे, आधीची कामे, वेळ किंवा साधनांच्या मर्यादेत योग्य काम उपलब्ध नाही. स्थानिक कृषी विज्ञान केंद्राशी संपर्क साधा.",
        "दव गोठण्यापूर्वी याच क्रमाने कामे पूर्ण करा. तरीही नुकसान होऊ शकते.",
    ),
}


def plan(s, rules, now, simulation=False, *, retriever=None):
    # Direct library users must also fail closed without retrieval. Only
    # the explicitly requested legacy fixture simulation can skip it.
    if not simulation and retriever is None:
        return None
    # The fast simulation may omit coverage. Evaluation may never do so.
    if retriever is not None and (not s.weather or not s.weather.hourly_forecast):
        return
    scope = window(s, now, simulation)
    if not scope:
        return
    end, codes, temps = scope
    expected = "simulation" if simulation else "approved"
    active = [r for r in rules if r.decision == expected]
    groups = list(candidates(s, active, now, codes, temps))
    if retriever is not None:
        if end <= now + timedelta(minutes=1):
            return
        started = monotonic()
        eligible = {item.rule.code: item.rule for _, choices in groups for item in choices}
        supported = retriever.supported(eligible, s.topic, codes, temps)
        refreshed = now + timedelta(seconds=monotonic() - started)
        if refreshed.date() != now.date() or not window(s, refreshed, simulation):
            return
        if hasattr(retriever, "check"):
            retriever.check(supported, refreshed)
        now = refreshed
        groups = [
            (pid, [item for item in items if item.rule.code in supported]) for pid, items in groups
        ]
    # A one-minute handoff allowance before starting. Schedule backwards from the cutoff.
    selected = solve(
        groups,
        s.resources.resources,
        (end - now) // timedelta(minutes=1) - 1,
        s.constraints.cost_below_inr,
        serial=s.publication is not None,
    )
    if not selected:
        return
    names, reason, unmet, warning = COPY[s.language]
    cursor = end - timedelta(minutes=sum(t.usage[0] for t in selected))
    tasks = []
    for n, item in enumerate(selected, 1):
        r = item.rule
        cursor += timedelta(minutes=item.usage[0])
        need = {k: float(v) if k != "workers" else v for k, v in zip(FIELDS, item.usage[1:]) if v}
        if "pump" in r.equipment:
            need["pump_available"] = True
        ref = dict(
            source=r.source,
            published=r.published.isoformat(),
            district=r.district,
            state=r.state,
            crop=r.crop,
            stage=r.stage,
            action=item.action,
            reviewed=True,
            equipment=r.equipment,
        )
        if hasattr(retriever, "citation"):
            ref["grounding"] = retriever.citation(r.code, supported[r.code])
        explanation = reason.format(n=n, level=names[LEVELS.index(item.level)], m=item.usage[0])
        if retriever is not None and r.evidence_reason:
            explanation += " " + getattr(r.evidence_reason, s.language)
        tasks.append(
            dict(
                task_id=item.task_id,
                plot_id=item.plot_id,
                priority=n,
                status="PENDING",
                deadline=cursor.isoformat(),
                action=item.action,
                required_resources=need,
                references=[ref],
                reason=explanation,
            )
        )
    covered = {t.plot_id for t in selected}
    risks = [unmet.format(p=p) for p, _ in groups if p not in covered] + [warning]
    result = dict(
        tasks=tasks,
        estimated_cost_inr=float(sum(t.usage[-1] for t in selected)),
        remaining_risks=risks,
    )
    SCHEMA.validate(result)
    return result
