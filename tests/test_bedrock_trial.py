import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock

from agent.aws_check import tool_response
from agent.bedrock_trial import MODEL, SingleCall, run


class TestNova(unittest.TestCase):
    def test_one_call(self):
        session = Mock()
        api = session.client.return_value
        response = tool_response(
            "route_turn",
            {"intent": "change", "change": {"water_litres": 1000, "pump_available": False}},
            1,
        )
        response["ResponseMetadata"] = {"RequestId": "fake"}
        api.converse.return_value = response
        with redirect_stdout(StringIO()) as out:
            run(session)
        self.assertIn("Save this change?", out.getvalue())
        api.converse.assert_called_once()
        self.assertEqual(api.converse.call_args.kwargs["inferenceConfig"]["maxTokens"], 256)
        self.assertEqual(session.client.call_args.kwargs["config"].retries["total_max_attempts"], 1)

    def test_no_retry_even_after_error(self):
        runtime = Mock()
        runtime.converse.side_effect = TimeoutError()
        adapter = SingleCall(runtime)
        with self.assertRaises(TimeoutError):
            adapter.converse(modelId=MODEL, toolConfig={})
        with self.assertRaises(ValueError):
            adapter.converse(modelId=MODEL, toolConfig={})
        runtime.converse.assert_called_once()
