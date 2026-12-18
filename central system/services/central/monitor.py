"""Provider polling and independent durable farm reviews."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx

from .database import one, query
from .incidents import reminders, review
from .risk import SEVERE
from .scheduler import MINUTE, claim, fail, locked
from .weather import fetch, fingerprint, instant, normalize, retry_after


def accept(engine, job, data, now):
    with engine.begin() as c:
        loc = locked(c, job, now)
        if not loc:
            return False
        area = loc["id"]
        previous = one(
            c,
            "SELECT data,content_hash FROM weather_forecasts WHERE id=:w",
            w=loc["forecast_id"],
        )
        digest = fingerprint(data)
        wid = loc["forecast_id"]
        if previous:
            old = previous["data"]
            key = "issued_at" if data["issued_at"] else "updated_at"
            if instant(data[key]) < instant(old[key]) or (
                data["issued_at"]
                and data[key] == old[key]
                and digest != previous["content_hash"]
            ):
                raise ValueError("Older or ambiguous provider run")
        changed = not previous or previous["content_hash"] != digest
        if changed:
            wid = query(
                c,
                """INSERT INTO weather_forecasts(location_id,source,issued_at,fetched_at,valid_until,data,content_hash)
                VALUES(:a,:s,:i,:n,:e,:d,:h) RETURNING id""",
                a=area,
                s=data["source"],
                i=data["issued_at"],
                n=now,
                e=data["valid_until"],
                d=data,
                h=digest,
            ).scalar_one()
        # This cursor survives a crash between the provider commit and fan-out.
        query(
            c,
            """UPDATE farms SET review_at=:n WHERE location_id=:a AND monitoring
            AND (current_forecast IS DISTINCT FROM :w OR current_assessment IS NULL)""",
            n=now,
            a=area,
            w=wid,
        )
        active = any(
            h.get("simulation_label") in SEVERE for h in data["hourly_forecast"]
        ) or one(
            c,
            """SELECT 1 FROM incidents i JOIN farms f ON i.farm_id=f.id
            WHERE location_id=:a AND i.status='OPEN' AND monitoring""",
            a=area,
        )
        delay = 15 if active and job["provider"] == "SIMULATION" else 60
        query(
            c,
            """UPDATE weather_locations SET forecast_id=:w,last_success=:n,last_error=NULL,
            last_change=CASE WHEN :changed THEN :n ELSE last_change END,failures=0,
            lease_token=NULL,lease_until=NULL,next_check_at=:due WHERE id=:a""",
            a=area,
            w=wid,
            n=now,
            changed=changed,
            due=now + delay * MINUTE,
        )
        return True


def drain(engine, now, limit=100):
    with engine.connect() as c:
        due = query(
            c,
            """SELECT farmer_id,id FROM farms WHERE monitoring AND review_at<=:n
             ORDER BY review_at,id LIMIT :limit""",
            n=now,
            limit=limit,
        ).all()
    errors = []
    for owner, fid in due:
        try:
            with engine.begin() as c:
                review(c, owner, fid, now)
        except Exception as exc:
            # Leave this farm due after rollback. Continue other farms independently.
            errors.append(exc)
    reminders(engine, now)
    if errors:
        raise ExceptionGroup("Pending farm reviews", errors)


def tick(engine, clock, provider, load):
    def poll(job):
        try:
            raw = load(job)
            now = clock()
            accept(engine, job, normalize(raw, provider, now), now)
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            AttributeError,
        ) as exc:
            now = clock()
            delay = (
                retry_after(exc.response, now)
                if isinstance(exc, httpx.HTTPStatusError)
                else 0
            )
            fail(
                engine,
                job,
                now,
                str(exc.response.status_code)
                if isinstance(exc, httpx.HTTPStatusError)
                else type(exc).__name__,
                delay,
            )

    jobs = claim(engine, clock(), provider)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(poll, jobs))
    drain(engine, clock())


def client_for_weather():
    import ssl

    # Load system roots without inheriting diagnostic key-log paths.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    return httpx.Client(verify=context)


def run(engine, stop):
    """Opt-in live weather only. No replay or bulletin URLs in this process."""
    with client_for_weather() as client:
        while not stop.is_set():
            try:
                tick(
                    engine,
                    lambda: datetime.now(UTC),
                    "OPEN_METEO",
                    lambda job: fetch(job, client),
                )
            except Exception:
                logging.error("Monitor cycle failed, retrying next minute")
            stop.wait(60)


if __name__ == "__main__":
    import argparse
    from threading import Event

    from .database import local_db, migrate
    from .simulation import setup

    parser = argparse.ArgumentParser(
        description="Weather-only pilot on fixed synthetic Jaipur coordinates"
    )
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    # Deliberately isolated from both Phase 1 and Gate 2. Never dispatch messages.
    with local_db(".local/weather") as url:
        engine = migrate(url)
        try:
            with engine.begin() as c:
                if not one(c, "SELECT 1 FROM farms"):
                    setup(c)
                    query(
                        c,
                        "UPDATE weather_locations SET provider='OPEN_METEO',next_check_at=now()",
                    )
            if args.once:
                with client_for_weather() as client:
                    tick(
                        engine,
                        lambda: datetime.now(UTC),
                        "OPEN_METEO",
                        lambda job: fetch(job, client),
                    )
                with engine.connect() as c:
                    print(
                        dict(
                            one(
                                c,
                                "SELECT last_error,last_success,next_check_at,w.data->'current' AS weather,r.data->>'severity' AS risk FROM weather_locations l JOIN farms f ON f.location_id=l.id LEFT JOIN weather_forecasts w ON w.id=l.forecast_id LEFT JOIN risk_assessments r ON r.id=f.current_assessment",
                            )
                        )
                    )
            else:
                run(engine, Event())
        finally:
            engine.dispose()
