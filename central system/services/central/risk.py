"""Replay-only rules. Never turn an unreviewed live temperature into crop advice."""

from .scheduler import MINUTE
from .weather import HOUR, instant

LEVELS = ("UNKNOWN", "LOW", "MODERATE", "HIGH", "CRITICAL")
SEVERE = LEVELS[3:]
RULE = "jaipur-simulation-1"


def regional(weather, advisories, now, area_key):
    flags = set(weather["quality"] if weather else ["NO_FORECAST"])
    stale = not weather or instant(weather["fresh_until"]) <= now
    if stale:
        flags.add("STALE")
    eligible = (
        weather and weather["source"] == "SIMULATION" and area_key == "jaipur-demo"
    )
    if not eligible:
        flags.add("NO_REVIEWED_RULE")
    windows = []
    levels = []
    # Only join adjacent complete hours. Gaps make withdrawal unsafe.
    if eligible and not stale:
        for sample in weather["hourly_forecast"]:
            start = instant(sample["time"])
            end = start + HOUR
            if end <= now:
                continue
            label = sample["simulation_label"]
            if label == "UNKNOWN" or any(v is None for v in sample.values()):
                flags.add("INCOMPLETE")
                continue
            levels.append(label)
            if label in SEVERE:
                if windows and windows[-1]["end"] == start.isoformat():
                    windows[-1]["end"] = end.isoformat()
                else:
                    windows.append(dict(start=start.isoformat(), end=end.isoformat()))
    level = max(levels, key=LEVELS.index, default="UNKNOWN")
    if flags and level not in SEVERE:
        level = "UNKNOWN"
    # Official bulletins are context only. A cold-wave bulletin cannot prove plot frost.
    refs = [
        dict(
            issuer=b["issuer"],
            reference=b["reference"],
            issued_at=b["issued_at"],
            category=b["category"],
        )
        for b in advisories
    ]
    if refs and level == "LOW":
        level = "UNKNOWN"
    times = [now + (15 if level in SEVERE else 60) * MINUTE]
    if weather:
        times.append(instant(weather["fresh_until"]))
    times.extend(instant(b["valid_until"]) for b in advisories)
    for win in windows:
        times.extend(instant(t) for t in win.values())
    return dict(
        severity=level,
        windows=windows,
        stale=stale,
        quality=sorted(flags),
        reasons=sorted(flags) or ["Synthetic hourly labels"],
        source_references=refs,
        rule_version=RULE if eligible else "unreviewed",
        next_review=min(t for t in times if t > now).isoformat(),
    )


def assess(region, farm):
    plots = []
    for plot in farm["plots"]:
        pair = (plot["crop"], plot["growth_stage"])
        level = "UNKNOWN"
        if region["rule_version"] == RULE and region["severity"] != "UNKNOWN":
            # These two outcomes reproduce the agreed fictional fixtures only.
            if pair == ("Tomato", "Fruiting"):
                level = region["severity"]
            if pair == ("Wheat", "Vegetative"):
                level = "LOW"
        plots.append(dict(plot_id=str(plot["plot_id"]), risk_level=level))
    window = next(iter(region["windows"]), {})
    # A regional warning remains visible even without a supported plot match.
    return {
        **{k: v for k, v in region.items() if k != "next_review"},
        "hazard_type": "FROST",
        "farm_id": str(farm["farm_id"]),
        "scope": "REGIONAL",
        "confidence": None,
        "expected_start": window.get("start"),
        "expected_end": window.get("end"),
        "plot_assessments": plots,
    }
