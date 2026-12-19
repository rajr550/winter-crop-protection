"""Read-only per-plot evidence review using the advisor v1 wire contract."""

from datetime import datetime

from ..ingestion.frost import ROWS
from ..validation.models import Snapshot
from ..vulnerability.scope import LEVELS, window
from .frost import Scenario, review


def review_snapshot(db, encoder, snapshot: Snapshot, now: datetime):
    stock = snapshot.resources
    weather = snapshot.weather
    if snapshot.risk.farm_id != stock.farm_id or (weather and weather.farm_id != stock.farm_id):
        raise ValueError("Farm mismatch across snapshot components")
    # Reuse S1 freshness and coverage checks. Simulated weather cannot be field evidence.
    scope = window(snapshot, now, simulation=False)
    levels = {a.plot_id: a.risk_level for a in snapshot.risk.plot_assessments}
    inventory = stock.resources
    reports = []
    for plot in snapshot.plots:
        crop = (plot.crop or "").strip().casefold()
        stage = (plot.growth_stage or "").strip().casefold()
        level = levels.get(plot.plot_id)
        result = dict(plot_id=plot.plot_id, risk_level=level, publishable=False)
        reports.append(result)
        if not any(r["crop"] == crop and stage in r["stages"] for r in ROWS):
            result["gap"] = "No matching crop and stage. Do not substitute another stage."
            continue
        available = []
        if inventory.workers:
            available.append("labour")
        if inventory.water_litres:
            available.append("water")
        if plot.area_acres and (inventory.protective_cover_acres or 0) >= plot.area_acres:
            available.append("cover")
        # v1 cannot confirm monitoring, drainage, irrigation lines or continuous supply.
        # Do not infer those from pump availability or a positive water balance.
        eligible = bool(scope and scope[0] > now and level in LEVELS and plot.area_acres)
        minimum = None
        if eligible:
            minimum = min(
                (
                    h.temperature_c
                    for h in weather.hourly_forecast
                    if snapshot.risk.expected_start <= h.time <= snapshot.risk.expected_end
                    and h.temperature_c is not None
                ),
                default=None,
            )
        scenario = Scenario(
            crop=crop,
            stage=stage,
            cultivar=(plot.variety or "").strip(),
            question=f"{crop} {stage} frost {snapshot.topic}",
            resources=available,
            water_l=inventory.water_litres,
            area_ha=plot.area_acres * 0.40468564224 if plot.area_acres else None,
            minimum_c=minimum,
            frost_warning=eligible and minimum is not None,
        )
        report = review(db, encoder, scenario)
        if not scenario.frost_warning:
            report["review"].append(
                "No eligible live forecast window or plot risk. References only."
            )
        result["evidence"] = report
    return dict(
        status="expert_review_required",
        publishable=False,
        plots=reports,
        location=snapshot.location.model_dump(),
        resource_version=stock.version,
        topic=snapshot.topic,
        preview=snapshot.preview,
        note="Independent literature review. No shared allocation or approval for this district.",
    )
