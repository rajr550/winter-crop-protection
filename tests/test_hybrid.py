from unittest.mock import Mock

from agent.aws_check import tool_response
from frontend.hybrid import NovaRouter


def test_bedrock_bounded_and_private():
    runtime = Mock()
    response = tool_response("route_turn", {"intent": "weather"}, 1)
    response["ResponseMetadata"] = {"RequestId": "fixture"}
    runtime.converse.return_value = response
    router = NovaRouter(runtime)
    assert router.route("pump failed", [], "en").intent == "change"
    runtime.converse.assert_not_called()
    result = router.route("How cold is it outside?", [{"content": "private history"}], "en")
    assert result.intent == "weather"
    assert router.source == "bedrock"
    assert "private history" not in str(runtime.converse.call_args)
    assert runtime.converse.call_args.kwargs["inferenceConfig"]["maxTokens"] == 256
    router.calls = 10
    assert router.route("How cold is it outside?", [], "en").intent == "clarify"
    runtime.converse.assert_called_once()


def test_provider_failure_does_not_write_or_retry():
    runtime = Mock()
    runtime.converse.side_effect = TimeoutError()
    router = NovaRouter(runtime)
    assert router.route("my farm is flooded", [], "en").intent == "clarify"
    assert router.source == "fallback"
    runtime.converse.assert_called_once()
