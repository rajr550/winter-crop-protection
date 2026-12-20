import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from agent.aws_check import ACCOUNT, emulated_queue, isolated_aws
from agent.aws_runtime import CloudDisabled, client, connect_queue
from agent.aws_trial import exercise, temporary_queues, trial_session


class TrialGuardTests(unittest.TestCase):
    def test_closed_by_default(self):
        for source in ["env", "profile", "local"]:
            with self.assertRaises(CloudDisabled):
                trial_session(source=source)

    def test_no_fallback_to_another_identity(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(CloudDisabled):
            trial_session(allow_aws=True, source="env")

    def test_file_source_with_session_token(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {"LOCALAPPDATA": folder}),
        ):
            path = Path(folder) / "WinterCrop" / "private" / "trial.env"
            path.parent.mkdir(parents=True)
            path.write_text(
                f"CROP_AWS_ACCOUNT_ID={ACCOUNT}\nAWS_ACCESS_KEY_ID=ASIAtest\nAWS_SECRET_ACCESS_KEY=fake\nAWS_SESSION_TOKEN=sample==\n"
            )
            with (
                patch("boto3.Session") as session,
                patch("agent.aws_trial.verify_identity") as check,
            ):
                trial_session(allow_aws=True, source="local")
                check.assert_called_once_with(session.return_value, ACCOUNT)
                self.assertEqual(session.call_args.kwargs["aws_session_token"], "sample==")


@unittest.skipUnless(find_spec("moto"), "install requirements-dev.txt")
class TrialTests(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        for cm in (redirect_stdout(self.out), patch("agent.aws_trial.time.sleep")):
            cm.__enter__()
            self.addCleanup(cm.__exit__, None, None, None)

    def test_team_cannot_provision_missing_pair(self):
        from uuid import uuid4
        from agent.aws_trial import pilot_queues
        with isolated_aws() as session:
            with self.assertRaises(CloudDisabled), pilot_queues(
                session, ACCOUNT, uuid4().hex, existing_only=True
            ):
                self.fail("Missing pilot")
            self.assertFalse(client(session, "sqs").list_queues().get("QueueUrls"))

    def test_reuse_empty_pilot_and_block_pending_events(self):
        from uuid import uuid4
        from agent.aws_trial import pilot_queues

        with isolated_aws() as session:
            run = uuid4().hex
            with pilot_queues(session, ACCOUNT, run) as first:
                url = first.url
            with pilot_queues(session, ACCOUNT, run) as second:
                self.assertEqual(url, second.url)
                client(session, "sqs").send_message(
                    QueueUrl=url, MessageGroupId="pilot", MessageDeduplicationId="one",
                    MessageBody="synthetic")
            with self.assertRaises(RuntimeError), pilot_queues(session, ACCOUNT, run):
                self.fail("Expected stale messages to block startup")

    def test_three_events_cleanup_keeps_production_queue(self):
        with isolated_aws() as session:
            url, dlq = emulated_queue(session)
            sqs = client(session, "sqs")
            with temporary_queues(session, ACCOUNT) as binding:
                self.assertNotIn(binding.url, (url, dlq))
                with self.assertRaises(ValueError):
                    connect_queue(session, binding.url, ACCOUNT)
                self.assertEqual(exercise(binding)["deliveries"], 3)
            self.assertEqual(set(sqs.list_queues()["QueueUrls"]), {url, dlq})

    def test_cleanup_after_worker_failure(self):
        with isolated_aws() as session:
            sqs = client(session, "sqs")
            with self.assertRaisesRegex(RuntimeError, "worker failed"):
                with temporary_queues(session, ACCOUNT):
                    raise RuntimeError("worker failed")
            self.assertFalse(sqs.list_queues().get("QueueUrls"))

    def test_cleanup_when_second_creation_fails(self):
        with isolated_aws() as session:
            sqs = client(session, "sqs")
            orig = sqs.create_queue

            def create(**kwargs):
                if kwargs["QueueName"].endswith("-events.fifo"):
                    raise RuntimeError("denied")
                return orig(**kwargs)

            with (
                patch("agent.aws_trial.client", return_value=sqs),
                patch.object(sqs, "create_queue", side_effect=create),
                self.assertRaisesRegex(RuntimeError, "denied"),
                temporary_queues(session, ACCOUNT),
            ):
                self.fail("unreachable")
            self.assertFalse(sqs.list_queues().get("QueueUrls"))
