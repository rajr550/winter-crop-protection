"""Run one long-polling consumer per ECS task. Scale with the FIFO group count."""

import argparse
import json
import os
import threading
import time
from contextlib import contextmanager

from .aws_runtime import (
    RECEIVE_LIMIT,
    VISIBILITY,
    CloudDisabled,
    client,
    connect_queue,
    live_session,
)
from .contracts import Event
from .engine import Agent
from .store import Store, sql
from .tools import Router, Service


def log(label, **fields):
    print(json.dumps(dict(operation=label, **fields)), flush=True)


def model(*, allow_aws=False, session=None):
    provider = os.getenv("MODEL_PROVIDER", "bedrock")
    if provider == "commands":
        from .commands import Commands

        return Commands()
    if provider == "bedrock":
        if session is None and not allow_aws:
            raise CloudDisabled(
                "Bedrock inference is disabled. Use --chat without --live-model for offline testing."
            )
        model_id = os.environ["BEDROCK_MODEL_ID"]
        session = session or live_session(allow_aws=allow_aws)
        return Router(model_id, bedrock=client(session, "bedrock-runtime"))
    if provider == "openai":
        return Router(
            os.getenv("OPENAI_MODEL", "gpt-6.2-sol"), openai_key=os.environ["OPENAI_API_KEY"]
        )
    raise ValueError("unsupported model provider")


@contextmanager
def heartbeat(queue, url, handle, interval=40):
    done = threading.Event()

    def renew():
        while not done.wait(interval):
            try:
                queue.change_message_visibility(
                    QueueUrl=url, ReceiptHandle=handle, VisibilityTimeout=VISIBILITY
                )
            except Exception as exc:
                log("renew_failed", error=type(exc).__name__)

    thread = threading.Thread(target=renew, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(timeout=2)


def poll(queue, url, agent, *, wait_seconds=20):
    data = queue.receive_message(
        QueueUrl=url,
        MaxNumberOfMessages=1,
        WaitTimeSeconds=wait_seconds,
        VisibilityTimeout=VISIBILITY,
        MessageSystemAttributeNames=[
            "MessageGroupId",
            "MessageDeduplicationId",
            "ApproximateReceiveCount",
        ],
    )
    for m in data.get("Messages", []):
        start = time.monotonic()
        attr = m["Attributes"]
        attempt = int(attr["ApproximateReceiveCount"])
        meta = dict(request_id=m["MessageId"], receive=attempt)
        event = None
        try:
            event = Event.model_validate_json(m["Body"])
            if (
                event.farmer_id != attr["MessageGroupId"]
                or event.event_id != attr["MessageDeduplicationId"]
            ):
                event = None
                raise PermissionError("bad FIFO attributes")
            meta.update(event_id=event.event_id, incident_id=event.incident_id)
            with heartbeat(queue, url, m["ReceiptHandle"]):
                agent.process(event)
            queue.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
            log("completed", latency_ms=int(1000 * (time.monotonic() - start)), **meta)
        except Exception as exc:
            log("failed", error=type(exc).__name__, **meta)
            if event and attempt >= RECEIVE_LIMIT:
                agent.store.review(event, "SQS_RETRY_LIMIT")
            if getattr(getattr(agent.store, "db", None), "closed", False):
                raise


def flush(store, service):
    # Only the oldest unacknowledged frame per farmer is eligible. The gateway
    # deduplicates delivery IDs even if both tasks race or an ACK is lost.
    with store.tx() as c:
        rows = sql(
            c,
            """SELECT id,farmer,body FROM m2_outbox o WHERE delivered=0
           AND NOT EXISTS (SELECT 1 FROM m2_outbox x WHERE x.delivered=0 AND x.farmer=o.farmer
             AND (x.created<o.created OR (x.created=o.created AND x.id<o.id)))
           ORDER BY created LIMIT 20""",
        ).fetchall()
    for did, farmer, body in rows:
        try:
            service.deliver(did, farmer, json.loads(body))
        except Exception as exc:
            log("delivery_retry", delivery_id=did, error=type(exc).__name__)
        else:
            store.row_write("UPDATE m2_outbox SET delivered=1 WHERE id=?", did)
            log("delivery", delivery_id=did, destination="gateway")


def deliver_loop(dsn, service):
    store = Store(dsn)
    while True:
        flush(store, service)
        time.sleep(2)


def configured_advisor(env):
    if not env.get("ADVISOR_URL"):
        return None
    key = env["ADVISOR_SIGNING_KEY"]
    if key == env["CENTRAL_SIGNING_KEY"]:
        raise ValueError("advisor and central signing keys must be different")
    return Service(env["ADVISOR_URL"], key, "advisor")


def main():
    parser = argparse.ArgumentParser(
        description="AWS SQS worker. Live use may incur charges.", allow_abbrev=False
    )
    parser.add_argument(
        "--allow-aws",
        action="store_true",
        help="Explicitly allow chargeable AWS requests for this process",
    )
    args = parser.parse_args()
    if not args.allow_aws:
        parser.error("AWS disabled. Use python -m agent.aws_check for the local integration test.")
    env = os.environ
    dsn = env["DATABASE_URL"]
    if not dsn.startswith(("postgresql://", "postgres://")):
        raise ValueError("workers require shared PostgreSQL")
    service = Service(env["CENTRAL_URL"], env["CENTRAL_SIGNING_KEY"])
    advisor = configured_advisor(env)
    try:
        session = live_session(allow_aws=args.allow_aws)
        binding = connect_queue(session, env["QUEUE_URL"], env["CROP_AWS_ACCOUNT_ID"])
    except (CloudDisabled, ValueError) as exc:
        parser.error(str(exc))
    router = model(session=session)
    agent = Agent(Store(dsn), service, router, advisor)
    deliveries = threading.Thread(target=deliver_loop, args=(dsn, service), daemon=True)
    deliveries.start()
    while deliveries.is_alive():
        poll(binding.sqs, binding.url, agent)
    raise RuntimeError("delivery worker stopped")


if __name__ == "__main__":
    main()
