import io
import os
import socket
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from agent import demo, worker
from agent.aws_check import ACCOUNT, REGION, chat, emulated_queue, isolated_aws, smoke
from agent.aws_runtime import (
    QUEUE_NAME,
    RECEIVE_LIMIT,
    VISIBILITY,
    CloudDisabled,
    connect_queue,
    live_session,
    publish_saved_event,
    verify_identity,
)


class GuardTests(unittest.TestCase):
    def test_cli_no_implicit_opt_in(self):
        with (
            patch.dict(os.environ, {"MODEL_PROVIDER": "bedrock", "BEDROCK_MODEL_ID": "fake"}),
            patch("agent.worker.live_session") as session,
            patch("agent.worker.Store") as store,
            redirect_stderr(io.StringIO()),
        ):
            for main, args in [
                (worker.main, []),
                (worker.main, ["--allow"]),
                (demo.main, ["--chat", "--live-model"]),
            ]:
                with patch("sys.argv", ["test", *args]), self.assertRaises(SystemExit) as error:
                    main()
                self.assertEqual(error.exception.code, 2)
            session.assert_not_called()
            store.assert_not_called()

    def test_session_requires_opt_in_region_and_account_before_sdk(self):
        with patch.dict(os.environ, {}, clear=True), patch.dict("sys.modules", {"boto3": None}):
            with self.assertRaises(CloudDisabled):
                live_session(allow_aws=True)
            os.environ["AWS_DEFAULT_REGION"] = REGION
            os.environ["CROP_AWS_ACCOUNT_ID"] = "1"
            with self.assertRaises(CloudDisabled):
                live_session(allow_aws=True)
            os.environ["CROP_AWS_ACCOUNT_ID"] = ACCOUNT
            with self.assertRaises(CloudDisabled):
                live_session()

    @unittest.skipUnless(find_spec("yaml"), "install requirements-dev.txt")
    def test_template_requires_ack_and_matches_runtime(self):
        import yaml

        path = Path(__file__).resolve().parents[1] / "infra" / "worker.yaml"
        stack = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        params = stack["Parameters"]
        self.assertEqual(params["WorkerCount"]["Default"], "0")
        self.assertEqual(params["BillingAcknowledgement"]["Default"], "BLOCKED")
        rule = stack["Rules"]["RequireBillingAcknowledgement"]["Assertions"][0]
        self.assertEqual(rule["Assert"], ["BillingAcknowledgement", "I_ACCEPT_AWS_CHARGES"])
        resources = stack["Resources"]
        for key in ("Queue", "DeadLetters", "QueuePolicy", "DeadLetterAlarm"):
            self.assertEqual(resources[key]["Condition"], "CreateQueue")
        queue = resources["Queue"]["Properties"]
        self.assertEqual(queue["QueueName"], QUEUE_NAME)
        self.assertEqual(int(queue["VisibilityTimeout"]), VISIBILITY)
        self.assertEqual(int(queue["RedrivePolicy"]["maxReceiveCount"]), RECEIVE_LIMIT)
        permissions = resources["WorkerRole"]["Properties"]["Policies"][0]["PolicyDocument"][
            "Statement"
        ]
        actions = permissions[0]["Action"]
        self.assertIn("sqs:GetQueueAttributes", actions)
        self.assertNotIn("sqs:SendMessage", actions)


@unittest.skipUnless(find_spec("moto"), "install requirements-dev.txt")
class LocalAwsTests(unittest.TestCase):
    def test_interactive_queue_approval(self):
        output = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=[
                    "Mere paas sirf 1000 litre paani hai aur pump kharab hai",
                    "haan",
                    "resources",
                    "quit",
                ],
            ),
            redirect_stdout(output),
        ):
            chat("en")
        self.assertIn("Pump available — No, Water (L) — 1000", output.getvalue())

    def test_full_conversation(self):
        with redirect_stdout(io.StringIO()):
            result = smoke()
        self.assertEqual(result["delivered"], 4)
        self.assertEqual(result["plan_version"], 2)
        self.assertEqual(result["resource_version"], 6)
        self.assertEqual(result["converse_calls"], 5)

    def test_isolation_and_wrong_account(self):
        with patch.dict(os.environ, {"AWS_PROFILE": "must-never-load"}):
            with isolated_aws() as session:
                self.assertNotIn("AWS_PROFILE", os.environ)
                with self.assertRaisesRegex(AssertionError, "forbids network"):
                    socket.getaddrinfo("example.invalid", 443)
                with self.assertRaisesRegex(CloudDisabled, "mismatch"):
                    verify_identity(session, "000000000000")
            self.assertEqual(os.environ["AWS_PROFILE"], "must-never-load")

    def test_misconfigured_queues_fail_before_polling(self):
        with isolated_aws() as session:
            url, _ = emulated_queue(session, attempts=4)
            with self.assertRaisesRegex(ValueError, "Queue URL"):
                connect_queue(session, url.replace(REGION, "us-east-1"), ACCOUNT)
            with self.assertRaisesRegex(ValueError, "5 receives"):
                connect_queue(session, url, ACCOUNT)

    def test_fifo_and_redrive_without_ack(self):
        with isolated_aws() as session:
            url, dlq = emulated_queue(session)
            binding = connect_queue(session, url, ACCOUNT)
            fixture = demo.Fixture()
            self.addCleanup(fixture.db.db.close)
            event = fixture.event()
            publish_saved_event(binding, event)
            publish_saved_event(binding, event)

            def receive(source):
                return binding.sqs.receive_message(
                    QueueUrl=source,
                    MessageSystemAttributeNames=["All"],
                    VisibilityTimeout=0,
                    WaitTimeSeconds=0,
                ).get("Messages", [])

            for attempt in range(1, RECEIVE_LIMIT + 1):
                (msg,) = receive(url)
                attrs = msg["Attributes"]
                self.assertEqual(attrs["MessageGroupId"], event.farmer_id)
                self.assertEqual(attrs["MessageDeduplicationId"], event.event_id)
                self.assertEqual(int(attrs["ApproximateReceiveCount"]), attempt)
            self.assertEqual(receive(url), [])
            (failed,) = receive(dlq)
            self.assertEqual(failed["Body"], event.model_dump_json())
