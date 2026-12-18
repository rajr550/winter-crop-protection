"""Run the real AWS adapters on one laptop. No live mode or external endpoints."""

import argparse
import json
import os
import socket
from contextlib import contextmanager
from unittest.mock import patch

from .aws_runtime import (
    QUEUE_NAME,
    RECEIVE_LIMIT,
    VISIBILITY,
    client,
    connect_queue,
    publish_saved_event,
    verify_identity,
)
from .demo import Fixture, chat_loop
from .worker import flush, model, poll

REGION = "ap-south-1"
ACCOUNT = "123456789012"


@contextmanager
def isolated_aws():
    """Process-wide test sandbox. Only use in a standalone check or isolated tests."""
    blocked = AssertionError("The offline check forbids network access")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("AWS_", "BOTO", "MOTO_", "CROP_", "BEDROCK_", "OPENAI_"))
    }
    env.update(
        AWS_EC2_METADATA_DISABLED="true",
        AWS_CONFIG_FILE=os.devnull,
        AWS_SHARED_CREDENTIALS_FILE=os.devnull,
        BOTO_CONFIG=os.devnull,
        AWS_DEFAULT_REGION=REGION,
        MODEL_PROVIDER="bedrock",
        BEDROCK_MODEL_ID="local-stub",
    )
    with (
        patch.dict(os.environ, env, clear=True),
        patch.object(socket, "getaddrinfo", side_effect=blocked),
        patch.object(socket.socket, "connect", side_effect=blocked),
        patch.object(socket.socket, "connect_ex", side_effect=blocked),
    ):
        import boto3
        from botocore.httpsession import URLLib3Session
        from moto import mock_aws

        with patch.object(URLLib3Session, "send", side_effect=blocked), mock_aws():
            session = boto3.Session(
                region_name=REGION, aws_access_key_id="testing", aws_secret_access_key="testing"
            )
            yield session


def emulated_queue(session, attempts=RECEIVE_LIMIT):
    q = client(session, "sqs")
    attrs = dict(FifoQueue="true", SqsManagedSseEnabled="true", VisibilityTimeout=str(VISIBILITY))
    dlq = q.create_queue(QueueName="local-review.fifo", Attributes=attrs)["QueueUrl"]
    arn = q.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"][
        "QueueArn"
    ]
    redrive = json.dumps(dict(deadLetterTargetArn=arn, maxReceiveCount=attempts))
    url = q.create_queue(QueueName=QUEUE_NAME, Attributes=dict(attrs, RedrivePolicy=redrive))[
        "QueueUrl"
    ]
    return url, dlq


def tool_response(name, args, call):
    return dict(
        output={
            "message": {
                "role": "assistant",
                "content": [{"toolUse": {"toolUseId": str(call), "name": name, "input": args}}],
            }
        },
        stopReason="tool_use",
        usage=dict(inputTokens=1, outputTokens=1, totalTokens=2),
        metrics=dict(latencyMs=1),
    )


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


class OfflineGateway:
    def __init__(self, binding, fixture):
        self.binding = binding
        self.fixture = fixture
        self.frames = []

    def deliver(self, did, farmer, frame):
        require(farmer == self.fixture.farmer, "Unexpected recipient")
        self.frames.append(frame)

    def process(self, event):
        before = len(self.frames)
        publish_saved_event(self.binding, event)
        poll(self.binding.sqs, self.binding.url, self.fixture.agent, wait_seconds=0)
        flush(self.fixture.db, self)
        require(
            self.fixture.db.row("SELECT 1 FROM m2_receipts WHERE event=?", event.event_id),
            "Worker did not persist receipt",
        )
        if len(self.frames) > before:
            return self.frames[-1]


def chat(lang):
    with isolated_aws() as session:
        verify_identity(session, ACCOUNT)
        url, _ = emulated_queue(session)
        binding = connect_queue(session, url, ACCOUNT)
        f = Fixture(lang=lang)
        try:
            print("SIMULATION | Synthetic farm and planner. Local command parser. No live LLM.")
            gateway = OfflineGateway(binding, f)
            with patch("agent.worker.log") as log:

                def show(frame):
                    if frame:
                        print("[Local FIFO → worker → gateway]", frame["content"])
                    else:
                        print("No reply.", log.call_args)

                chat_loop(f, gateway.process, show)
        finally:
            f.db.db.close()


def smoke():
    """Use native SDK requests for all AWS boundaries, with canned Bedrock responses."""
    with isolated_aws() as session:
        from botocore.stub import Stubber

        verify_identity(session, ACCOUNT)
        url, _ = emulated_queue(session)
        binding = connect_queue(session, url, ACCOUNT)
        router = model(session=session)
        f = Fixture(lang="en", router=router)
        gateway = OfflineGateway(binding, f)
        frames = gateway.frames
        process = gateway.process

        try:
            with Stubber(router.bedrock) as runtime:
                tools = [
                    ("get_resources", {}),
                    ("route_turn", {"intent": "answer"}),
                    ("write_reply", {"text": "You have 3 workers.", "facts": [1]}),
                    (
                        "check_reply",
                        dict(
                            supported=True,
                            faithful=True,
                            non_prescriptive=True,
                            correct_language=True,
                        ),
                    ),
                    (
                        "route_turn",
                        {
                            "intent": "change",
                            "change": {"water_litres": 1000, "pump_available": False},
                        },
                    ),
                ]
                for n, (name, args) in enumerate(tools):
                    runtime.add_response("converse", tool_response(name, args, n))
                event = f.event()
                publish_saved_event(binding, event)
                process(event)  # same ID, exercise native FIFO deduplication
                require(
                    len(frames) == 1 and frames[0]["plan_version"] == 1,
                    "Initial plan was not delivered",
                )
                process(f.inbound("How many workers do I have?"))
                require(
                    len(frames) == 2 and frames[-1]["content"].startswith("You have 3 workers."),
                    "Model continuation failed",
                )
                process(f.inbound("Mere paas 1000 litre paani hai aur pump kharab hai"))
                require(
                    frames[-1]["type"] == "CONFIRMATION_REQUEST"
                    and f.data["resources"]["version"] == 5,
                    "Unexpected resource change before approval",
                )
                process(f.inbound(prompt=frames[-1]))
                require(
                    len(frames) == 4
                    and frames[-1]["plan_version"] == 2
                    and f.data["resources"]["version"] == 6,
                    "Expected one revised plan",
                )
                runtime.assert_no_pending_responses()
                counts = binding.sqs.get_queue_attributes(
                    QueueUrl=url,
                    AttributeNames=[
                        "ApproximateNumberOfMessages",
                        "ApproximateNumberOfMessagesNotVisible",
                    ],
                )["Attributes"]
                require(all(int(v) == 0 for v in counts.values()), "Queue did not drain")
                return dict(
                    mode="offline",
                    network="blocked",
                    identity="emulated",
                    fifo="emulated",
                    bedrock="scripted",
                    converse_calls=len(tools),
                    delivered=len(frames),
                    resource_version=f.data["resources"]["version"],
                    plan_version=frames[-1]["plan_version"],
                )
        finally:
            f.db.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--chat", action="store_true", help="Run an interactive local FIFO session")
    parser.add_argument("--lang", choices=["en", "hi", "mr"], default="en")
    args = parser.parse_args()
    print("OFFLINE | Network disabled during check. Local AWS emulator and scripted Bedrock only.")
    try:
        if args.chat:
            return chat(args.lang)
        result = smoke()
    except ModuleNotFoundError as exc:
        raise SystemExit(
            f"Missing {exc.name}. Install requirements-dev.txt for the offline check."
        ) from None
    print("PASS", json.dumps(result))


if __name__ == "__main__":
    main()
