"""Fixed Jaipur test input. No temperature here is an agronomic threshold."""

from datetime import UTC, datetime

from . import domain as d
from .database import query
from .demo import seed, uid
from .weather import FIELDS, HOUR

START = datetime.fromisoformat("2026-12-18T18:00:00+05:30")


def setup(c):
    seed(c, False)
    profile = d.fixture("profile")
    data = d.fixture("farm")
    data["location"] = profile["location"]
    query(
        c,
        "UPDATE farmers SET profile=:p WHERE id=:o",
        p={k: profile[k] for k in ("location", "name", "preferred_language")},
        o=uid(101),
    )
    d.register(c, uid(101), data, profile, seed=data)
    query(
        c,
        "INSERT INTO push_subscriptions(farmer_id,endpoint,keys) VALUES(:o,:endpoint,:keys)",
        o=uid(101),
        **d.fixture("subscription"),
    )
    return query(
        c,
        "UPDATE weather_locations SET next_check_at=:n WHERE area_key='jaipur-demo' RETURNING id",
        n=START,
    ).scalar_one()


def replay(now, severity="LOW", offset=0):
    base = START.astimezone(UTC)
    times = [base + i * HOUR for i in range(24)]
    current = d.fixture("weather")["current"]
    units = {k: v[1] for k, v in FIELDS.items()}
    values = {k: current[v[0]] for k, v in FIELDS.items()}
    return dict(
        issued_at=now.isoformat(),
        timezone="GMT",
        utc_offset_seconds=0,
        current_units=units,
        hourly_units=units,
        current=dict(time=now.astimezone(UTC).isoformat(), **values),
        hourly=dict(
            time=[t.isoformat() for t in times],
            **{k: [v] * 24 for k, v in values.items()},
        ),
        labels={
            t.isoformat(): severity if 8 + offset <= i < 12 + offset else "LOW"
            for i, t in enumerate(times)
        },
    )
