"""Explicitly enabled, time-limited AWS connections for a synthetic local pilot."""

import re
from contextlib import contextmanager

from agent.aws_runtime import CloudDisabled, verify_identity
from agent.aws_trial import pilot_queues, temporary_queues
from agent.bedrock_trial import MODEL, REGION, SingleCall
from agent.commands import Commands
from agent.tools import Router


class NovaRouter:
    def __init__(self, runtime):
        self.runtime = runtime
        self.backup = None
        self.calls = 0
        self.source = "commands"
        self.last = "plan"

    def route(self, text, history, lang):
        # Keep exact button commands and all chat history on the laptop.
        self.source = "commands"
        result = Commands().route(text, history, lang)
        if result.intent == "clarify" and len(text) <= 300 and self.calls < 10:
            self.calls += 1
            try:
                result = Router(MODEL, bedrock=SingleCall(self.runtime)).route(text, [], lang)
                self.source = "bedrock"
                result = result.model_copy(update={"style": lang})
            except Exception as exc:
                print("Bedrock unavailable:", type(exc).__name__, flush=True)
                self.source = "fallback"
        elif result.intent == "clarify":
            self.source = "fallback"
        if self.source == "fallback" and self.backup is not None:
            self.backup.last = self.last
            result = self.backup.route(text, history, lang)
            if self.backup.source == "qwen":
                self.source = "qwen"
        self.last = result.intent
        return result


def session(*, private_file=False):
    import boto3
    import botocore.session

    cfg = botocore.session.get_session().full_config["profiles"]
    if private_file:
        from agent.aws_trial import env_session
        from agent.aws_runtime import client

        s, account = env_session("local")
        identity = client(s, "sts").get_caller_identity()
        if not re.fullmatch(
            rf"arn:aws:iam::{account}:user/(?:.*/)?winter-crop-agent", identity["Arn"]
        ):
            raise CloudDisabled("Expected the winter-crop-agent IAM user.")
        return s, account
    arn = cfg.get("crop-hybrid", {}).get("login_session", "")
    match = re.fullmatch(r"arn:aws:iam::([0-9]{12}):user/(?:.*/)?winter-crop-agent", arn)
    if not match:
        raise CloudDisabled("Sign in as winter-crop-agent on profile crop-hybrid.")
    account = match[1]
    expected = cfg.get("crop-trial", {}).get("login_session", "").split(":")
    if len(expected) > 4 and expected[4] != account:
        raise CloudDisabled("Unexpected account")
    s = boto3.Session(profile_name="crop-hybrid", region_name="ap-south-1")
    if s.get_credentials().method != "login":
        raise CloudDisabled("Expected a temporary browser login.")
    verify_identity(s, account)
    return s, account


@contextmanager
def connect(*, private_file=False, pilot_id=None):
    from botocore.config import Config

    s, account = session(private_file=private_file)
    runtime = s.client(
        "bedrock-runtime",
        region_name=REGION,
        config=Config(
            ignore_configured_endpoint_urls=True,
            connect_timeout=5,
            read_timeout=30,
            retries={"total_max_attempts": 1},
        ),
    )
    queues = pilot_queues(s, account, pilot_id) if pilot_id else temporary_queues(s, account)
    with queues as binding:
        yield NovaRouter(runtime), binding
