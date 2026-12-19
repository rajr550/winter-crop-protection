"""Exercise the hybrid adapter against emulated AWS only. Uses disposable loopback PostgreSQL."""

from unittest.mock import Mock, patch

import local
from agent.aws_check import ACCOUNT, tool_response
from agent.aws_trial import temporary_queues
from botocore.httpsession import URLLib3Session
from hybrid import NovaRouter
import boto3
from moto import mock_aws
from uuid import uuid4


def check():
    runtime = Mock()
    response = tool_response("route_turn", {"intent": "weather"}, 1)
    response["ResponseMetadata"] = {"RequestId": "fixture"}
    runtime.converse.return_value = response
    local.router = NovaRouter(runtime)
    local.LIVE = True  # Label only. Both AWS clients below are test doubles.
    local.models = local.Double()
    with (
        mock_aws(),
        patch.object(URLLib3Session, "send", side_effect=AssertionError("external call")),
    ):
        session = boto3.Session(
            region_name="ap-south-1", aws_access_key_id="testing", aws_secret_access_key="testing"
        )
        with (
            temporary_queues(session, ACCOUNT) as queues,
            local.Joint().running(local.models, queue_binding=queues) as pilot,
        ):
            local.p = pilot
            local.checkpoint(pilot)
            for agent in pilot.consumers:
                agent.router = local.router
            local.change(dict(action="chat", text="How cold is the farm?", lang="en"), str(uuid4()))
            assert local.latest["source"] == "bedrock"
            runtime.converse.assert_called_once()
            local.change(dict(action="chat", text="pump failed", lang="en"), str(uuid4()))
            assert local.pending["change"] == {"pump_available": False}
            local.change(
                dict(action="confirm", id=local.pending["confirmation_id"], accepted=True),
                str(uuid4()),
            )
            result = local.state()
            assert result["plan"]["version"] == 4
            assert result["resources"]["resources"]["water_litres"] == 8000
            assert result["resources"]["resources"]["pump_available"] is False
    print("PASS emulated FIFO, scripted Nova, shared database, approval and replan")


if __name__ == "__main__":
    check()
