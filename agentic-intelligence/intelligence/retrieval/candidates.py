"""Match reviewed rules and reconcile work across language and plan changes."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING
from math import ceil
from uuid import UUID, uuid5

from ..validation.models import Rule
from ..vulnerability.scope import LEVELS, matches


@dataclass(frozen=True)
class Candidate:
    plot_id: str
    level: str
    task_id: str
    action: str
    rule: Rule
    # minutes, workers, litres, electricity hours, cover acres, INR
    usage: tuple


def normalize(text):
    return " ".join(text.casefold().split())


def identity(s, plot, rule, now, vocabulary):
    if s.publication:
        # Work identity is independent of translation, assessment and plan revision.
        task = str(uuid5(UUID(s.publication.incident_id), f"{plot.plot_id}/{rule.code}"))
        if task in s.publication.retired or task in s.expired_task_ids:
            return
        for old in [*s.previous_tasks,*s.constraints.excluded_tasks]:
            if old.task_id == task and (getattr(old,"status",None)!="PENDING"
                    or not old.deadline or old.deadline<=now):
                return
        return task
    action = getattr(rule.action, s.language)
    blocked = set(s.expired_task_ids)
    reuse = None
    for old in [*s.previous_tasks, *s.constraints.excluded_tasks]:
        if old.plot_id != plot.plot_id:
            continue
        codes = vocabulary.get(normalize(old.action), set())
        pending = (getattr(old, "status", None) == "PENDING" and old.deadline
                   and old.deadline > now and old.task_id not in blocked)
        # An unrecognised historic failure may be a paraphrase. Withhold this plot.
        if not codes and not pending:
            return
        if rule.code in codes:
            if not pending:
                return
            if old.action == action:
                reuse = old.task_id
    if reuse and any(t.task_id == reuse for t in s.constraints.excluded_tasks):
        return
    if reuse:
        return reuse
    # Member 2 identifies pending work by plot and exact localized action.
    reserved = blocked | {t.task_id for t in [*s.previous_tasks, *s.constraints.excluded_tasks]}
    for index in range(len(reserved) + 1):
        key = f"{plot.plot_id}/{rule.code}/{action}/{index}"
        uid = str(uuid5(UUID(s.risk.assessment_id), key))
        if uid not in reserved:
            return uid


def candidates(s, rules, now, codes, temps):
    levels = {a.plot_id: a.risk_level for a in s.risk.plot_assessments}
    vocabulary = {}
    for rule in rules:
        for text in [*rule.action.model_dump().values(), *rule.aliases]:
            vocabulary.setdefault(normalize(text), set()).add(rule.code)
    for plot in sorted(s.plots, key=lambda p: (LEVELS.index(levels[p.plot_id])
                       if levels.get(p.plot_id) in LEVELS else 3, p.plot_id)):
        level = levels.get(plot.plot_id)
        if level not in LEVELS:
            continue
        choices = []
        for rule in rules:
            if not matches(rule, plot, s.location, now.date(), codes, temps):
                continue
            if s.mode == "guidance" and s.topic not in ("general", "priority", "timing") and s.topic not in rule.topics:
                continue
            if set(rule.equipment).intersection(s.constraints.exclude_equipment):
                continue
            if "pump" in rule.equipment and s.resources.resources.pump_available is not True:
                continue
            uid = identity(s, plot, rule, now, vocabulary)
            if not uid:
                continue
            area = Decimal(str(plot.area_acres))

            def scale(rate, unit="0.001"):
                return (Decimal(str(rate)) * area).quantize(Decimal(unit), rounding=ROUND_CEILING)

            minutes = rule.setup_travel_min + ceil(scale(rule.minutes_per_acre))
            if s.publication and rule.electricity_hours_per_acre:
                # Conservative pilot: continuous verified supply through the cutoff.
                end=min(s.risk.expected_start,s.constraints.finish_by or s.risk.expected_start)
                if not any(w.start<=now and w.end>=end for w in s.publication.power):
                    continue
                minutes=max(minutes,rule.setup_travel_min+ceil(scale(rule.electricity_hours_per_acre)*60))
            usage = (minutes, rule.workers, scale(rule.litres_per_acre),
                     scale(rule.electricity_hours_per_acre), scale(rule.covers_per_acre),
                     scale(rule.inr_per_acre, "0.01"))
            choices.append(Candidate(plot.plot_id, level, uid, getattr(rule.action, s.language), rule, usage))
        yield plot.plot_id, choices
