"""Check outgoing Member 2 bodies against Member 1's checked-in OpenAPI contract."""

import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from agent.demo import Fixture


@unittest.skipUnless(find_spec("jsonschema"), "install requirements-integration.txt")
class CentralContract(unittest.TestCase):
    def test_plan_approval_reminder_and_callbacks(self):
        from jsonschema import Draft202012Validator, FormatChecker

        path = Path(__file__).resolve().parents[1] / "central system/contracts/openapi.json"
        api = json.loads(path.read_text(encoding="utf-8"))
        fixture = Fixture(lang="en")
        self.addCleanup(fixture.db.db.close)

        def validate(route, method, body):
            endpoint = api["paths"][route][method]
            schema = endpoint["requestBody"]["content"]["application/json"]["schema"]
            validator = Draft202012Validator(
                {"components": api["components"], **schema}, format_checker=FormatChecker()
            )
            validator.validate(body)

        writes = {
            "schedule": ("/api/v1/incidents/{incident_id}/followups", "post"),
            "patch": ("/api/v1/farms/{farm_id}/resources", "patch"),
            "publish": ("/api/v1/incidents/{incident_id}/plan", "put"),
        }
        with patch.object(fixture, "tool", wraps=fixture.tool) as tool:
            first = fixture.agent.process(fixture.event())
            confirm = fixture.chat("pump failed")
            final = fixture.chat(prompt=confirm)
        seen = set()
        for call in tool.call_args_list:
            op = call.args[1]
            if op in writes:
                validate(*writes[op], call.kwargs["body"])
                seen.add(op)
        self.assertEqual(seen, set(writes))
        for frame in (first, confirm, final):
            validate(
                "/internal/v1/deliveries",
                "post",
                {"delivery_id": frame["message_id"], "farmer_id": fixture.farmer, "frame": frame},
            )
