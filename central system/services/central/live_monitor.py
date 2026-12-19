"""Run the weather loop on an existing, dedicated live Central database."""

import os
import signal
from threading import Event

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from .database import query
from .monitor import run


def database_url(value):
    url = make_url(value)
    if url.drivername not in ("postgresql", "postgresql+psycopg") or not url.host:
        raise ValueError("Expected a PostgreSQL server")
    if url.query.get("sslmode") != "verify-full":
        raise ValueError("Use sslmode=verify-full and a trusted CA")
    return url.set(drivername="postgresql+psycopg")


def validate(engine):
    with engine.connect() as c:
        if query(c, "SELECT EXISTS(SELECT 1 FROM weather_locations WHERE provider IS DISTINCT FROM 'OPEN_METEO')").scalar_one():
            raise RuntimeError("Use a dedicated database without simulated locations")
        if not query(c, """SELECT EXISTS(SELECT 1 FROM farms f JOIN weather_locations w
            ON f.location_id=w.id WHERE f.monitoring AND w.provider='OPEN_METEO')""").scalar_one():
            raise RuntimeError("No monitored Open-Meteo farms configured")


def main():
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    engine = create_engine(database_url(os.environ["MONITOR_DATABASE_URL"]),
                           pool_pre_ping=True, hide_parameters=True)
    try:
        validate(engine)
        run(engine, stop)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
