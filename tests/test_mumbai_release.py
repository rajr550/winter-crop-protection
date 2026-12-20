"""Mumbai change sets and rollback must stay offline unless explicitly submitted."""

import json
from unittest.mock import Mock

import pytest

import mumbai_release as release
import team_check
from private_pilot import Bridge


def test_no_aws_in_preview(monkeypatch):
    for name in ("check", "aws", "stack_outputs"):
        monkeypatch.setattr(
            release, name, Mock(side_effect=AssertionError("unexpected AWS access"))
        )
    plan = release.stage("foundation")
    assert plan["ChangeSetType"] == "CREATE"
    assert "AWS::Lambda::Url" not in plan["TemplateBody"]
    assert "AWS::Lambda::Permission" not in plan["TemplateBody"]
    assert "AWS::SQS" not in plan["TemplateBody"]
    assert plan["Parameters"] == []
    version = release.stage("rollback", "a" * 64)
    assert version["ChangeSetType"] == "UPDATE"
    with pytest.raises(ValueError):
        release.stage("rollback", "anything")


def test_no_writes_on_failed_plan_check(monkeypatch):
    api = Mock()
    monkeypatch.setattr(release, "aws", api)
    monkeypatch.setattr(release, "check", Mock(side_effect=RuntimeError("blocked")))
    with pytest.raises(RuntimeError, match="blocked"):
        release.stage("foundation", submit=True)
    api.assert_not_called()


def test_rollback_checksum(monkeypatch):
    monkeypatch.setattr(release, "check", lambda: "1" * 12)
    monkeypatch.setattr(release, "stack_outputs", lambda account: {"State": "example"})
    api = Mock(return_value={"ChecksumSHA256": "different"})
    monkeypatch.setattr(release, "aws", api)
    with pytest.raises(ValueError, match="checksum"):
        release.stage("rollback", "a" * 64, True)
    assert [c.args[:2] for c in api.call_args_list] == [("s3api", "head-object")]


def test_review_only_submission(monkeypatch):
    monkeypatch.setattr(release, "check", lambda: "1" * 12)
    calls = []

    def api(service, op, flag, filename):
        calls.append((service, op))
        request = json.loads(release.Path(filename.removeprefix("file://")).read_text())
        assert request["StackName"] == "farmsaathi-mumbai"
        assert request["ChangeSetType"] == "CREATE"

    monkeypatch.setattr(release, "aws", api)
    release.stage("foundation", submit=True)
    assert calls == [("cloudformation", "create-change-set")]


def test_mumbai_profile_and_alias():
    assert team_check.PROFILE == "farm-team"
    assert team_check.REGION == "ap-south-1"
    arn = Bridge(None, "ACCOUNT_ID").function
    policy = json.loads((release.ROOT / "infra/iam-templates/TeamInvokeOnly.json").read_text())
    assert arn == policy["Statement"][0]["Resource"]
    assert arn.endswith(":farmsaathi-api:pilot")


def test_private_function_has_no_queue_dependency(monkeypatch):
    account = "3" * 12
    outputs = dict(State="farmsaathi-mumbai-state-test", ApiRole="mock", LiveVersion="2")
    monkeypatch.setattr(team_check, "stack_outputs", lambda _: outputs)

    def fake(service, op, *args, **kwargs):
        assert service == "lambda"
        if op == "get-function-configuration":
            assert args[-1] == "pilot"
            return dict(
                Version="2",
                Role="mock",
                Handler="frontend.pilot_api.handler",
                State="Active",
                Environment={"Variables": {"BUCKET": outputs["State"]}},
                CodeSha256="test",
            )

    monkeypatch.setattr(team_check, "aws", fake)
    assert team_check.check_function(account) == (account, "test")
    outputs["LiveVersion"] = "3"
    with pytest.raises(RuntimeError, match="version"):
        team_check.check_function(account)
