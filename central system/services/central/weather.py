"""Provider boundary. Only the replay adapter can supply synthetic severity labels."""

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

from .database import one, query

FIELDS = {
    "temperature_2m": ("temperature_c", "°C"),
    "relative_humidity_2m": ("humidity_percent", "%"),
    "dew_point_2m": ("dew_point_c", "°C"),
    "wind_speed_10m": ("wind_speed_kmh", "km/h"),
    "cloud_cover": ("cloud_cover_percent", "%"),
}
HOUR = timedelta(hours=1)


def instant(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Offset required")
    return dt.astimezone(UTC)


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def fetch(job, client):
    point = job["point"]
    fields = ",".join(FIELDS)
    response = client.get(
        "https://api.open-meteo.com/v1/forecast",
        params=dict(
            latitude=point["latitude"],
            longitude=point["longitude"],
            timezone="GMT",
            temperature_unit="celsius",
            wind_speed_unit="kmh",
            forecast_days=3,
            current=fields,
            hourly=fields,
        ),
        timeout=8,
    )
    response.raise_for_status()
    return response.json()


def retry_after(response, now):
    value = response.headers.get("retry-after", "")
    if value.isdecimal():
        return min(int(value), 31536000)
    try:
        return max(0, (parsedate_to_datetime(value) - now).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0


def normalize(raw, source, now):
    if raw["utc_offset_seconds"] != 0 or raw["timezone"] not in ("GMT", "UTC"):
        raise ValueError("Expected GMT")
    flags = set()

    def sample(section, index=None):
        block = raw[section]
        units = raw[section + "_units"]
        result = {}
        for field, (name, unit) in FIELDS.items():
            if units[field] != unit:
                raise ValueError("Unit mismatch")
            v = block[field]
            if index is not None:
                if not isinstance(v, list) or len(v) != len(block["time"]):
                    raise ValueError("Array mismatch")
                v = v[index]
            if v is None:
                flags.add("MISSING")
            elif (
                type(v) not in (int, float)
                or not math.isfinite(v)
                or (unit == "%" and not 0 <= v <= 100)
                or (unit == "km/h" and v < 0)
            ):
                raise ValueError("Invalid measurement")
            result[name] = v
        return result

    def stamp(s):
        # Provider returns naive ISO times when GMT is explicitly requested.
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is not None and dt.utcoffset() != timedelta():
            raise ValueError("Time offset")
        return dt.replace(tzinfo=UTC)

    times = [stamp(t) for t in raw["hourly"]["time"]]
    current = stamp(raw["current"]["time"])
    if (
        not times
        or len(times) > 96
        or current > now
        or not times[0] <= now < times[-1] + HOUR
    ):
        raise ValueError("Invalid horizon")
    if current + 2 * HOUR <= now:
        raise ValueError("Expired current conditions")
    for a, b in zip(times, times[1:], strict=False):
        if b <= a:
            raise ValueError("Run order")
        if b - a != HOUR:
            flags.add("GAP")
    hours = [
        dict(time=t.isoformat(), **sample("hourly", i)) for i, t in enumerate(times)
    ]
    conditions = sample("current")
    issue = None
    if source == "SIMULATION":
        issue = instant(raw["issued_at"])
        if issue > now:
            raise ValueError("Future issue")
        # Labels apply to individual hours, never to interpolated gaps.
        for hour in hours:
            label = raw["labels"].get(hour["time"], "UNKNOWN")
            if label not in ("UNKNOWN", "LOW", "MODERATE", "HIGH", "CRITICAL"):
                raise ValueError("Severity")
            hour["simulation_label"] = label
    elif source == "OPEN_METEO":
        flags.add("ISSUE_TIME_UNKNOWN")
    else:
        raise ValueError("Unsupported source")
    return dict(
        source=source,
        issued_at=issue.isoformat() if issue else None,
        updated_at=current.isoformat(),
        valid_from=times[0].isoformat(),
        valid_until=(times[-1] + HOUR).isoformat(),
        fresh_until=min(current + 2 * HOUR, times[-1] + HOUR).isoformat(),
        stale=False,
        current=conditions,
        hourly_forecast=hours,
        quality=sorted(flags),
        provider_point={k: raw.get(k) for k in ("latitude", "longitude")},
        units={name: unit for name, unit in FIELDS.values()},
    )


def import_bulletin(c, area, doc, now):
    """Operator-verified manual import. Preserve original identity across NDMA relays."""
    loc = one(
        c, "SELECT area_key FROM weather_locations WHERE id=:a FOR UPDATE", a=area
    )
    issued = instant(doc["issued_at"])
    end = instant(doc["valid_until"])
    if (
        not loc
        or loc["area_key"] not in doc["coverage"]
        or doc["publisher"] not in ("IMD", "NDMA")
        or doc["issuer"] not in ("IMD", "NDMA")
        or issued > now
        or end <= issued
        or doc["status"] not in ("ACTIVE", "CANCELLED")
        or not doc["reference"]
        or not doc["category"]
    ):
        raise ValueError("Unverified coverage or bulletin")
    changed = query(
        c,
        """INSERT INTO bulletins VALUES(:a,:i,:r,:t,:e,:d)
        ON CONFLICT DO NOTHING""",
        a=area,
        i=doc["issuer"],
        r=doc["reference"],
        t=issued,
        e=end,
        d=doc,
    ).rowcount
    if changed:
        query(
            c,
            "UPDATE farms SET review_at=:n WHERE location_id=:a AND monitoring",
            a=area,
            n=now,
        )
    return bool(changed)


def bulletins(c, area, now):
    # Filter expired/cancelled records AFTER choosing the newest revision.
    return list(
        query(
            c,
            """SELECT document FROM (SELECT DISTINCT ON(issuer,reference) *
        FROM bulletins WHERE location_id=:a AND issued_at<=:n ORDER BY issuer,reference,issued_at DESC) x
        WHERE valid_until>:n AND document->>'status'='ACTIVE' ORDER BY issuer,reference""",
            a=area,
            n=now,
        ).scalars()
    )
