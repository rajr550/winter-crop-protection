"""One live SQS round trip with a synthetic frost incident, report and approval."""

import argparse
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .aws_runtime import (
    RECEIVE_LIMIT,
    VISIBILITY,
    CloudDisabled,
    _connect_queue,
    client,
    publish_saved_event,
    verify_identity,
)
from .demo import Fixture
from .worker import flush, poll

REGION = "ap-south-1"
PROFILE = "crop-trial"


def env_session(source):
    import boto3

    fields = {
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "CROP_AWS_ACCOUNT_ID",
    }
    if source == "local":
        path = Path(os.environ["LOCALAPPDATA"]) / "WinterCrop" / "private" / "trial.env"
        values = {}
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            name, sep, value = line.partition("=")
            name = name.strip()
            if not sep or name not in fields or name in values:
                raise CloudDisabled("Invalid or duplicate trial.env field.")
            values[name] = value.strip()
    elif source == "env":
        values = os.environ
    else:
        raise CloudDisabled("Unknown credential source")
    account = values.get("CROP_AWS_ACCOUNT_ID", "")
    key = values.get("AWS_ACCESS_KEY_ID")
    secret = values.get("AWS_SECRET_ACCESS_KEY")
    token = values.get("AWS_SESSION_TOKEN") or None
    if not re.fullmatch(r"[0-9]{12}", account) or not key or not secret:
        raise CloudDisabled("Expected a 12-digit AWS account ID and non-root AWS credentials.")
    if key.startswith("ASIA") and not token:
        raise CloudDisabled("Temporary credentials require AWS_SESSION_TOKEN.")
    session = boto3.Session(
        region_name=REGION,
        aws_access_key_id=key,
        aws_secret_access_key=secret,
        aws_session_token=token,
    )
    verify_identity(session, account)
    return session, account


def trial_session(*, allow_aws=False, source="profile"):
    if not allow_aws:
        raise CloudDisabled("AWS disabled. Use python -m agent.aws_check for the offline test.")
    if source != "profile":
        return env_session(source)
    import boto3
    import botocore.session

    cfg = botocore.session.get_session().full_config["profiles"].get(PROFILE, {})
    arn = cfg.get("login_session", "")
    match = re.fullmatch(r"arn:aws:(?:iam|sts)::([0-9]{12}):(?:user|role|assumed-role)/.+", arn)
    if not match:
        raise CloudDisabled("Sign in to the crop-trial profile with a non-root IAM identity.")
    session = boto3.Session(profile_name=PROFILE, region_name=REGION)
    if session.get_credentials().method != "login":
        raise CloudDisabled("Expected temporary AWS browser credentials only.")
    account = match[1]
    verify_identity(session, account)
    return session, account


def absent(sqs, name):
    try:
        sqs.get_queue_url(QueueName=name)
    except sqs.exceptions.QueueDoesNotExist:
        return True
    return False


@contextmanager
def temporary_queues(session, account, *, run_id=None, retain=False):
    """Only queues created for this run are eligible for cleanup."""
    sqs = client(session, "sqs")
    run = (run_id or uuid4()).hex
    created = []
    shared = dict(
        FifoQueue="true",
        SqsManagedSseEnabled="true",
        VisibilityTimeout=str(VISIBILITY),
        MessageRetentionPeriod="600",
    )

    def create(kind, **attrs):
        name = f"crop-trial-{run}-{kind}.fifo"
        if not absent(sqs, name):
            raise RuntimeError("Queue name collision. Existing queue left untouched.")
        print("Creating", name, flush=True)
        try:
            response = sqs.create_queue(QueueName=name, Attributes={**shared, **attrs})
        except Exception:
            print("Creation unconfirmed. Check this queue name in SQS:", name, flush=True)
            raise
        url = response["QueueUrl"]
        if url != f"{sqs.meta.endpoint_url}/{account}/{name}":
            raise RuntimeError(f"Unexpected queue URL. Inspect {name} manually.")
        created.append((name, url))
        time.sleep(1.1)
        return name, url

    try:
        _, dlq = create("review")
        arn = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"][
            "QueueArn"
        ]
        policy = json.dumps(dict(deadLetterTargetArn=arn, maxReceiveCount=RECEIVE_LIMIT))
        name, url = create("events", RedrivePolicy=policy)
        binding = _connect_queue(session, url, account, name)
        if binding.dead_letter_arn != arn:
            raise RuntimeError("Unexpected dead-letter destination")
        yield binding
        if retain:
            created.clear()
    finally:
        unresolved = []
        for name, url in reversed(created):
            try:
                sqs.delete_queue(QueueUrl=url)
                print("Deletion requested", name, flush=True)
            except Exception:
                unresolved.append(name)
        pending = [name for name, _ in created if name not in unresolved]
        for delay in (0, 2, 8, 20, 32):
            if not pending:
                break
            time.sleep(delay)
            try:
                pending = [name for name in pending if not absent(sqs, name)]
            except Exception:
                break
        if unresolved or pending:
            raise RuntimeError("Verify cleanup in SQS for " + ", ".join(unresolved + pending))
        if created:
            print("Verified removal of", len(created), "trial queues", flush=True)


@contextmanager
def pilot_queues(session, account, pilot_id, *, existing_only=False):
    """A dedicated pair for one synthetic pilot. Never purge existing messages."""
    from uuid import UUID

    run = UUID(pilot_id)
    name = f"crop-trial-{run.hex}-events.fifo"
    sqs = client(session, "sqs")
    if absent(sqs, name):
        if existing_only:
            raise CloudDisabled("Shared pilot not found. No resources created.")
        with temporary_queues(session, account, run_id=run, retain=True) as binding:
            yield binding
        return
    url = sqs.get_queue_url(QueueName=name)["QueueUrl"]
    binding = _connect_queue(session, url, account, name)
    review = f"crop-trial-{run.hex}-review.fifo"
    if not binding.dead_letter_arn.endswith(":" + review):
        raise RuntimeError("Unexpected pilot review queue")
    review_url = sqs.get_queue_url(QueueName=review)["QueueUrl"]
    counts = ["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible",
              "ApproximateNumberOfMessagesDelayed"]
    for target in (url, review_url):
        attrs = sqs.get_queue_attributes(QueueUrl=target, AttributeNames=counts)["Attributes"]
        if any(int(attrs[key]) for key in counts):
            raise RuntimeError("Previous pilot messages remain. Inspect SQS before restarting.")
    yield binding


def exercise(binding):
    fixture = Fixture(lang="en")
    frames = []

    class Gateway:
        def deliver(self, did, farmer, frame):
            if farmer != fixture.farmer:
                raise ValueError("Wrong recipient")
            frames.append(frame)

    def process(event):
        previous = len(frames)
        publish_saved_event(binding, event)
        poll(binding.sqs, binding.url, fixture.agent, wait_seconds=5)
        flush(fixture.db, Gateway())
        if len(frames) != previous + 1 or not fixture.db.row(
            "SELECT 1 FROM m2_receipts WHERE event=?", event.event_id
        ):
            raise RuntimeError("Expected one persisted reply per event")
        print(event.event_type, frames[-1]["content"])
        return frames[-1]

    try:
        initial = process(fixture.event())
        prompt = process(fixture.inbound("Mere paas sirf 1000 litre paani hai aur pump kharab hai"))
        if (
            initial.get("plan_version") != 1
            or prompt["type"] != "CONFIRMATION_REQUEST"
            or fixture.data["resources"]["version"] != 5
        ):
            raise RuntimeError("Unexpected plan or approval state")
        final = process(fixture.inbound(prompt=prompt))
        resources = fixture.data["resources"]
        values = resources["resources"]
        if (
            final.get("plan_version") != 2
            or resources["version"] != 6
            or values["water_litres"] != 1000
            or values["pump_available"] is not False
        ):
            raise RuntimeError("Approved update was not applied correctly")
        return dict(deliveries=len(frames), plan_version=2, water_litres=1000, pump_available=False)
    finally:
        fixture.db.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--allow-aws", action="store_true", help="Permit a single billable SQS trial"
    )
    parser.add_argument("--source", choices=("profile", "env", "local"), default="profile")
    args = parser.parse_args()
    try:
        session, account = trial_session(allow_aws=args.allow_aws, source=args.source)
    except CloudDisabled as exc:
        parser.error(str(exc))
    print("LIVE SQS | Mumbai | Synthetic farm, local worker, no model calls")
    with temporary_queues(session, account) as binding:
        result = exercise(binding)
    print("PASS", json.dumps(result))


if __name__ == "__main__":
    main()
