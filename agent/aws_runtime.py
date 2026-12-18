"""AWS boundary for the production worker and the central system's outbox publisher."""

import json
import os
import re
from dataclasses import dataclass

from .contracts import Event

QUEUE_NAME = "crop-agent-v1.fifo"
VISIBILITY = 120
RECEIVE_LIMIT = 5


class CloudDisabled(RuntimeError):
    pass


def client(session, name):
    from botocore.config import Config

    return session.client(
        name,
        config=Config(
            connect_timeout=4,
            read_timeout=30,
            ignore_configured_endpoint_urls=True,
            retries={"mode": "standard", "total_max_attempts": 2},
        ),
    )


def verify_identity(session, expected):
    identity = client(session, "sts").get_caller_identity()
    if identity["Account"] != expected:
        raise CloudDisabled("AWS account mismatch. No worker or inference request started.")
    if identity["Arn"].endswith(":root"):
        raise CloudDisabled("Use a scoped IAM role instead of root credentials.")


def live_session(*, allow_aws=False):
    """The explicit opt-in must precede even credential resolution or metadata lookup."""
    if not allow_aws:
        raise CloudDisabled("Live AWS access is disabled. Run python -m agent.aws_check locally.")
    account = os.getenv("CROP_AWS_ACCOUNT_ID", "")
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    if not re.fullmatch(r"[0-9]{12}", account) or not region:
        raise CloudDisabled("Set CROP_AWS_ACCOUNT_ID and AWS_DEFAULT_REGION before connecting.")
    import boto3

    session = boto3.Session(region_name=region)
    verify_identity(session, account)
    return session


@dataclass(frozen=True)
class QueueBinding:
    """Verified same-account regional FIFO queue. No resource creation in production."""

    sqs: object
    url: str
    arn: str
    dead_letter_arn: str


def connect_queue(session, url, account):
    return _connect_queue(session, url, account, QUEUE_NAME)


def _connect_queue(session, url, account, queue_name):
    sqs = client(session, "sqs")
    region = session.region_name
    partition = session.get_partition_for_region(region)
    expected_arn = f"arn:{partition}:sqs:{region}:{account}:{queue_name}"
    expected_url = f"{sqs.meta.endpoint_url}/{account}/{queue_name}"
    if url != expected_url:
        raise ValueError("Queue URL must match the regional SQS endpoint, account and v1 FIFO name")
    attrs = sqs.get_queue_attributes(
        QueueUrl=url,
        AttributeNames=[
            "QueueArn",
            "FifoQueue",
            "RedrivePolicy",
            "VisibilityTimeout",
            "SqsManagedSseEnabled",
            "KmsMasterKeyId",
        ],
    )["Attributes"]
    redrive = json.loads(attrs.get("RedrivePolicy", "{}"))
    dead = redrive.get("deadLetterTargetArn", "")
    prefix = expected_arn.rsplit(":", 1)[0] + ":"
    if (
        attrs.get("QueueArn") != expected_arn
        or attrs.get("FifoQueue") != "true"
        or int(attrs.get("VisibilityTimeout", 0)) < VISIBILITY
        or not (attrs.get("SqsManagedSseEnabled") == "true" or attrs.get("KmsMasterKeyId"))
        or int(redrive.get("maxReceiveCount", 0)) != RECEIVE_LIMIT
        or dead == expected_arn
        or not dead.startswith(prefix)
        or not dead.endswith(".fifo")
    ):
        raise ValueError(
            "Expected encrypted v1 FIFO, visibility >=120s and separate local FIFO DLQ after 5 receives"
        )
    return QueueBinding(sqs, url, expected_arn, dead)


def publish_saved_event(binding, event):
    """S1 only. Publish the already committed, server-owned event. Retry with identical IDs."""
    event = Event.model_validate(event)
    result = binding.sqs.send_message(
        QueueUrl=binding.url,
        MessageBody=event.model_dump_json(),
        MessageGroupId=event.farmer_id,
        MessageDeduplicationId=event.event_id,
    )
    return result["MessageId"]
