"""Fenced outbox dispatcher. A failed queue head blocks only that farmer."""

import asyncio
import json
import logging
import random
from datetime import UTC, datetime
from urllib.parse import urlsplit

from .database import one, query


def claim(engine, destination):
    with engine.begin() as c:
        # A leased or backed-off predecessor is still unpublished.
        row = one(
            c,
            """WITH due AS (
          SELECT d.delivery_id FROM outbox_events d
          WHERE destination=:dest AND state='PENDING' AND available_at<=now()
          AND (lease_until IS NULL OR lease_until<=now())
          AND (destination!='SQS' OR NOT EXISTS(
            SELECT 1 FROM outbox_events p WHERE p.farmer_id=d.farmer_id AND p.destination='SQS'
            AND p.sequence<d.sequence AND p.state NOT IN ('SENT','RECORDED','SKIPPED')))
          ORDER BY created_at,delivery_id LIMIT 1 FOR UPDATE SKIP LOCKED)
          UPDATE outbox_events e SET lease_token=gen_random_uuid(),lease_until=now()+interval '90 seconds',
          attempt=attempt+1 FROM due WHERE e.delivery_id=due.delivery_id RETURNING e.*""",
            dest=destination,
        )
        if row:
            query(
                c,
                "UPDATE delivery_attempts SET ended_at=now(),outcome='LEASE_EXPIRED' WHERE delivery_id=:d AND ended_at IS NULL",
                d=row["delivery_id"],
            )
            query(
                c,
                "INSERT INTO delivery_attempts(delivery_id,attempt) VALUES(:d,:a)",
                d=row["delivery_id"],
                a=row["attempt"],
            )
            return dict(row)


def finish(engine, row, state, error=None, delay=0):
    with engine.begin() as c:
        won = query(
            c,
            """UPDATE outbox_events SET state=:s,lease_token=NULL,lease_until=NULL,last_error=:err,
            available_at=now()+:delay*interval '1 second',finished_at=CASE WHEN :s='PENDING' THEN NULL ELSE now() END
            WHERE delivery_id=:d AND lease_token=:t AND lease_until>now()""",
            s=state,
            err=error,
            delay=delay,
            d=row["delivery_id"],
            t=row["lease_token"],
        ).rowcount
        if not won:
            return False
        query(
            c,
            "UPDATE delivery_attempts SET ended_at=now(),outcome=:s WHERE delivery_id=:d AND attempt=:a",
            s=state,
            d=row["delivery_id"],
            a=row["attempt"],
        )
        if state == "GONE":
            query(
                c,
                "UPDATE push_subscriptions SET enabled=false WHERE id=:id AND farmer_id=:o",
                id=row["target"],
                o=row["farmer_id"],
            )
        return True


def subscription(engine, row):
    with engine.connect() as c:
        return one(
            c,
            """SELECT s.endpoint,s.keys FROM push_subscriptions s
        JOIN notifications n ON n.farmer_id=s.farmer_id JOIN incidents i ON i.id=n.incident_id
        JOIN farms f ON f.id=i.farm_id AND f.farmer_id=s.farmer_id
        WHERE s.id=:s AND s.enabled AND s.farmer_id=:o AND n.id=:n AND i.id=:i
        AND i.revision=:r AND n.revision=i.revision AND f.monitoring AND n.acknowledged_at IS NULL
        -- An old withdrawal must never arrive as the current warning during a new threat.
        AND i.reason IS DISTINCT FROM 'CONSENT_WITHDRAWN'
        AND NOT EXISTS (SELECT 1 FROM incidents newer WHERE newer.farm_id=i.farm_id
            AND newer.hazard=i.hazard AND newer.id<>i.id
            AND (newer.opened_at>i.opened_at OR (i.status='CLOSED' AND newer.status='OPEN')))""",
            s=row["target"],
            o=row["farmer_id"],
            n=row["body"]["notification_id"],
            i=row["body"]["incident_id"],
            r=row["body"]["revision"],
        )


def sqs_sender(client, url):
    if not url.endswith(".fifo"):
        raise ValueError("FIFO queue required")

    def send(row):
        result = client.send_message(
            QueueUrl=url,
            MessageBody=json.dumps(row["body"], sort_keys=True, separators=(",", ":")),
            MessageGroupId=str(row["farmer_id"]),
            MessageDeduplicationId=str(row["event_id"]),
        )
        if not result.get("MessageId"):
            raise OSError("No SQS receipt")

    return send


def push_sender(engine, private_key, subject, send=None):
    import requests
    from pywebpush import webpush

    class NoRedirects(requests.Session):
        def request(self, *args, **kwargs):
            kwargs["allow_redirects"] = False
            return super().request(*args, **kwargs)

    send = send or webpush

    def push(row):
        sub = subscription(engine, row)
        if not sub:
            return "SKIPPED"
        # Restrict outbound traffic to specific trusted push services.
        url = urlsplit(sub["endpoint"])
        if url.scheme != "https" or url.netloc not in {
            "fcm.googleapis.com",
            "updates.push.services.mozilla.com",
            "web.push.apple.com",
        }:
            return "BLOCKED"
        age = (datetime.now(UTC) - row["created_at"]).total_seconds()
        ttl = min(600, int(1800 - age))
        if ttl <= 0:
            return "SKIPPED"
        result = send(
            subscription_info=dict(sub),
            data=json.dumps(row["body"]),
            vapid_private_key=private_key,
            vapid_claims={"sub": subject},
            requests_session=NoRedirects(),
            ttl=ttl,
            timeout=8,
        )
        result.raise_for_status()
        if not 200 <= result.status_code < 300:
            return "BLOCKED"
        return "SENT"

    return push


def dispatch(engine, destination, send, *, record=False):
    row = claim(engine, destination)
    if not row:
        return False
    try:
        if destination == "PUSH" and not subscription(engine, row):
            outcome = "SKIPPED"
        else:
            result = send(row)
            outcome = "RECORDED" if record else result or "SENT"
    except Exception as exc:
        # Avoid logging endpoint secrets or provider response bodies.
        status = getattr(getattr(exc, "response", None), "status_code", None)
        state = "PENDING"
        if destination == "PUSH" and status in (404, 410):
            state = "GONE"
        elif destination == "PUSH" and status in (400, 401, 403):
            state = "BLOCKED"
        delay = min(900, 2 ** min(row["attempt"], 10)) + random.random()
        from .weather import retry_after

        if status == 429:
            delay = max(delay, retry_after(exc.response, datetime.now(UTC)))
        finish(engine, row, state, str(status or type(exc).__name__), delay)
    else:
        finish(engine, row, outcome)
    return True


async def pump(engine, destination, send, stop, record=False):
    # Each channel has its own bounded execution slot. No transaction spans I/O.
    while not stop.is_set():
        try:
            if await asyncio.to_thread(
                dispatch, engine, destination, send, record=record
            ):
                continue
        except Exception as exc:
            logging.warning("Dispatcher %s: %s", destination, type(exc).__name__)
        await asyncio.sleep(0.2)
