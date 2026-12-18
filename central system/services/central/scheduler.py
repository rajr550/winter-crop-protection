"""Short, fenced database leases. Network I/O happens outside transactions."""

from datetime import timedelta
from random import uniform

from .database import one, query

MINUTE = timedelta(minutes=1)


def claim(engine, now, provider, limit=8):
    # SKIP LOCKED distributes work. A token also fences a worker after a crash.
    with engine.begin() as c:
        return (
            query(
                c,
                """WITH due AS (
          SELECT id FROM weather_locations l WHERE provider=:p AND next_check_at<=:now
          AND (lease_until IS NULL OR lease_until<=:now)
          AND EXISTS(SELECT 1 FROM farms WHERE location_id=l.id AND monitoring)
          ORDER BY next_check_at,id LIMIT :limit FOR UPDATE SKIP LOCKED)
          UPDATE weather_locations w SET lease_token=gen_random_uuid(),lease_until=:expiry
          FROM due WHERE w.id=due.id RETURNING w.*""",
                now=now,
                p=provider,
                limit=limit,
                expiry=now + 2 * MINUTE,
            )
            .mappings()
            .all()
        )


def renew(engine, job, now):
    with engine.begin() as c:
        return bool(
            query(
                c,
                """UPDATE weather_locations SET lease_until=:e
          WHERE id=:id AND lease_token=:t AND lease_until>:n""",
                id=job["id"],
                t=job["lease_token"],
                n=now,
                e=now + 2 * MINUTE,
            ).rowcount
        )


def locked(c, job, now):
    return one(
        c,
        """SELECT * FROM weather_locations WHERE id=:id AND lease_token=:t
        AND lease_until>:n FOR UPDATE""",
        id=job["id"],
        t=job["lease_token"],
        n=now,
    )


def fail(engine, job, now, reason, retry_seconds=0):
    with engine.begin() as c:
        if not locked(c, job, now):
            return False
        delay = max(
            retry_seconds, min(3600, 60 * 2 ** min(job["failures"], 6)) + uniform(0, 15)
        )
        query(
            c,
            """UPDATE weather_locations SET next_check_at=:due, failures=failures+1,
           last_error=:reason,lease_token=NULL,lease_until=NULL WHERE id=:id""",
            id=job["id"],
            reason=reason,
            due=now + timedelta(seconds=delay),
        )
        return True
