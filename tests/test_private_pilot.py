"""All credentials and Lambda operations here are fictional."""

import http.client
import io
import json
from datetime import datetime, timedelta, timezone
from threading import Thread
from unittest.mock import Mock

import pytest

import team_check
from agent.aws_runtime import CloudDisabled
from agent.free_plan import require_free_plan
from private_pilot import Bridge, HTTPServer, Local


def test_denied_plan_read_has_specific_message(monkeypatch):
    run = Mock(return_value=Mock(returncode=254, stderr=b"(AccessDeniedException) private ARN"))
    monkeypatch.setattr(team_check.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="freetier:GetAccountPlanState") as error:
        team_check.aws("freetier", "get-account-plan-state", region="us-east-1")
    assert "private ARN" not in str(error.value)
    run.assert_called_once()


def test_plan_only_without_queue_locator(tmp_path, monkeypatch):
    account = "2" * 12
    arn = f"arn:aws:iam::{account}:user/FarmSaathi-Shiv"
    (tmp_path / ".aws").mkdir()
    (tmp_path / ".aws/config").write_text(f"[profile farm-team]\nlogin_session={arn}\n")
    monkeypatch.setattr(team_check.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("CROP_AWS_ACCOUNT_ID", account)
    fake = Mock(
        side_effect=[
            dict(Account=account, Arn=arn),
            dict(
                accountId=account,
                accountPlanType="FREE",
                accountPlanStatus="ACTIVE",
                accountPlanExpirationDate=(
                    datetime.now(timezone.utc) + timedelta(days=1)
                ).isoformat(),
            ),
        ]
    )
    monkeypatch.setattr(team_check, "aws", fake)
    team_check.check()
    with pytest.raises(RuntimeError, match="FarmSaathi-team"):
        team_check.check(existing=True)
    assert fake.call_count == 2


def test_plan_checks_before_resource_queries(tmp_path, monkeypatch):
    account = "1" * 12
    arn = f"arn:aws:iam::{account}:user/FarmSaathi-Shiv"
    (tmp_path / ".aws").mkdir()
    (tmp_path / ".aws/config").write_text(f"[profile farm-team]\nlogin_session={arn}\n")
    (tmp_path / "FarmSaathi-team.json").write_text(
        json.dumps(dict(account=account, pilot="b" * 32))
    )
    monkeypatch.setattr(team_check.Path, "home", lambda: tmp_path)
    expiry = datetime.now(timezone.utc) + timedelta(days=3)
    plan = dict(
        accountId=account,
        accountPlanType="FREE",
        accountPlanStatus="ACTIVE",
        accountPlanExpirationDate=expiry,
    )
    session = Mock()
    for change in (
        {},
        {"accountPlanType": "PAID"},
        {"accountPlanStatus": "EXPIRED"},
        {"accountId": "2" * 12},
        {"accountPlanExpirationDate": expiry - timedelta(days=3)},
    ):
        report = plan | change
        session.client.return_value.get_account_plan_state.return_value = report
        fake = Mock(
            side_effect=[
                dict(Account=account, Arn=arn),
                json.loads(json.dumps(report, default=str)),
            ]
        )
        monkeypatch.setattr(team_check, "aws", fake)
        if change:
            with pytest.raises(RuntimeError):
                team_check.check(existing=True)
            with pytest.raises(CloudDisabled):
                require_free_plan(session, account)
        else:
            team_check.check()
            require_free_plan(session, account)
        assert fake.call_count == 2


def test_no_function_no_invocation():
    client = Mock()
    bridge = Bridge(client, "1" * 12)
    assert bridge.call("GET", "/unlisted", "")[0] == 404
    bridge.remaining = 0
    assert bridge.call("GET", "/snapshot", "")[0] == 429
    client.invoke.assert_not_called()


def test_loopback_only_with_constrained_transport():
    client = Mock()
    cookie = "__Host-farm=" + "f" * 64

    def invoke(**kwargs):
        event = json.loads(kwargs["Payload"])
        assert kwargs["InvocationType"] == "RequestResponse"
        assert event["rawPath"] in ("/action", "/snapshot")
        assert event["cookies"] == ([cookie] if event["rawPath"] == "/action" else [])
        obj = dict(statusCode=200, cookies=[cookie + "; Secure"], body='{"hosted":true}')
        return dict(StatusCode=200, Payload=io.BytesIO(json.dumps(obj).encode()))

    client.invoke.side_effect = invoke
    with HTTPServer(("127.0.0.1", 0), Local) as server:
        server.once = "test"
        server.token = "local"
        server.host = "127.0.0.1:" + str(server.server_port)
        server.bridge = Bridge(client, "1" * 12)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def get(path, headers=None, post=False):
            conn = http.client.HTTPConnection(server.host, timeout=3)
            conn.request(
                "POST" if post else "GET", path, body="{}" if post else None, headers=headers or {}
            )
            res = conn.getresponse()
            assert cookie.encode() not in res.read()
            conn.close()
            return res.status

        try:
            assert get("/snapshot") == 403
            assert get("/start/test") == 303
            assert get("/start/test") == 403
            auth = {"Cookie": "pilot=local"}
            assert get("/snapshot", auth | {"Host": "external.test"}) == 403
            assert get("/action", auth, True) == 403
            client.invoke.assert_not_called()
            assert get("/snapshot", auth) == 200
            assert (
                get(
                    "/action",
                    auth | {"Origin": "http://" + server.host, "Content-Type": "application/json"},
                    True,
                )
                == 200
            )
            assert client.invoke.call_count == 2
        finally:
            server.shutdown()
            thread.join()
