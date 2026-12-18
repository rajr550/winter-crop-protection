from uuid import uuid4

import pytest

from services.central.database import query
from services.central.delivery import claim, dispatch, finish, sqs_sender
from services.central.demo import seed


def test_fenced_fifo(engine):
    with engine.begin() as c:
        seed(c)
        query(
            c,
            """INSERT INTO outbox_events(event_id,destination,target,farmer_id,sequence,body)
            SELECT :id,destination,target,farmer_id,2,body FROM outbox_events WHERE destination='SQS'""",
            id=uuid4(),
        )
    first = claim(engine, "SQS")
    assert not claim(engine, "SQS")
    assert dispatch(engine, "PUSH", lambda row: None)
    with engine.begin() as c:
        query(c, "UPDATE outbox_events SET lease_until=now()")
    retry = claim(engine, "SQS")
    assert first["delivery_id"] == retry["delivery_id"]
    assert not finish(engine, first, "SENT")
    assert finish(engine, retry, "SENT")
    assert claim(engine, "SQS")["sequence"] == 2


def test_sqs_shape(engine, monkeypatch):
    monkeypatch.delenv("SSLKEYLOGFILE", raising=False)
    import json

    import boto3
    from botocore.stub import Stubber

    with engine.begin() as c:
        seed(c)
    row = claim(engine, "SQS")
    url = "https://sqs.ap-south-1.amazonaws.com/123456789012/crop-agent-v1.fifo"
    client = boto3.client(
        "sqs",
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with Stubber(client) as stub:
        stub.add_response(
            "send_message",
            {"MessageId": "received"},
            dict(
                QueueUrl=url,
                MessageGroupId=str(row["farmer_id"]),
                MessageDeduplicationId=str(row["event_id"]),
                MessageBody=json.dumps(
                    row["body"], sort_keys=True, separators=(",", ":")
                ),
            ),
        )
        sqs_sender(client, url)(row)
        stub.assert_no_pending_responses()


def test_invalid_device(engine, monkeypatch):
    monkeypatch.delenv("SSLKEYLOGFILE", raising=False)
    from requests import Response

    from services.central.delivery import push_sender

    with engine.begin() as c:
        seed(c)
        query(
            c,
            "UPDATE push_subscriptions SET endpoint='https://fcm.googleapis.com/test'",
        )

    def gone(**kwargs):
        response = Response()
        response.status_code = 410
        return response

    assert dispatch(
        engine, "PUSH", push_sender(engine, "test", "mailto:test@example.invalid", gone)
    )
    with engine.connect() as c:
        assert not query(c, "SELECT enabled FROM push_subscriptions").scalar_one()
        assert (
            query(
                c, "SELECT state FROM outbox_events WHERE destination='PUSH'"
            ).scalar()
            == "GONE"
        )


def test_fifo_other_farmer_and_retry(engine):
    from services.central.demo import uid
    from services.central.dispatcher import report

    with engine.begin() as c:
        seed(c)
        query(
            c,
            "UPDATE outbox_events SET available_at=now()+interval '10 minutes' WHERE destination='SQS'",
        )
        query(
            c,
            """INSERT INTO outbox_events(event_id,destination,target,farmer_id,sequence,body)
        SELECT :id,destination,:target,:owner,1,body FROM outbox_events WHERE destination='SQS'""",
            id=uuid4(),
            target=str(uid(201)),
            owner=uid(201),
        )
    other = claim(engine, "SQS")
    assert other["farmer_id"] == uid(201)
    assert finish(engine, other, "SENT")
    assert not claim(engine, "SQS")
    assert any(r["state"] == "PENDING" for r in report(engine))


def test_stale_push_suppressed(engine):
    with engine.begin() as c:
        seed(c)
        query(c, "UPDATE incidents SET revision=revision+1")
    assert dispatch(engine, "PUSH", lambda _: pytest.fail("stale warning sent"))
    with engine.connect() as c:
        assert (
            query(
                c, "SELECT state FROM outbox_events WHERE destination='PUSH'"
            ).scalar()
            == "SKIPPED"
        )
