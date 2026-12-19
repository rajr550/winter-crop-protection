import pytest

from services.central.database import query
from services.central.live_monitor import database_url, validate
from services.central.monitor import tick
from services.central.simulation import START, replay, setup


def test_database_transport():
    with pytest.raises(ValueError):
        database_url("postgresql://localhost/farm?sslmode=disable")
    assert database_url("postgresql://localhost/farm?sslmode=verify-full").drivername == "postgresql+psycopg"


def test_open_meteo_cycle(engine):
    with pytest.raises(RuntimeError, match="No monitored"):
        validate(engine)
    with engine.begin() as c:
        setup(c)
    with pytest.raises(RuntimeError, match="simulated"):
        validate(engine)
    with engine.begin() as c:
        query(c, "UPDATE weather_locations SET provider='OPEN_METEO'")
    validate(engine)
    calls = []

    def load(job):
        calls.append(job["id"])
        return replay(START, "HIGH")

    for _ in range(2):
        tick(engine, lambda: START, "OPEN_METEO", load)
    assert len(calls) == 1
    with engine.connect() as c:
        assert query(c, "SELECT last_success FROM weather_locations").scalar_one() == START
        assert query(c, "SELECT data->>'severity' FROM risk_assessments").scalar_one() == "UNKNOWN"
        assert query(c, "SELECT count(*) FROM incidents").scalar_one() == 0
