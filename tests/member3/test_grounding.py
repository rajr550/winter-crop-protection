"""No online model, farm, credentials or database required. All records are fictional."""
from contextlib import ExitStack
from datetime import timedelta
from io import BytesIO
import json
from pathlib import Path
import secrets
import sys
import unittest
from unittest.mock import MagicMock, patch

import boto3
from botocore.stub import ANY, Stubber
from starlette.testclient import TestClient

from agent.contracts import now
from agent.demo import Fixture
from agent.tools import Service

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agentic-intelligence"))
from intelligence.api import create_app
from intelligence.ingestion.catalogue import load
from intelligence.ingestion.index import index
from intelligence.retrieval.grounding import EvidenceUnavailable, Grounding, configured_retriever
from intelligence.retrieval.store import TITAN, digest, embed
from intelligence.smoke import example, headers
from intelligence.validation.models import Rule


TEXT = "Fictional document for contract tests only."
HASH = digest(TEXT)
KEY = secrets.token_urlsafe(32)
PATH = "/internal/v1/optimize"


def fixture_rule():
    row = next(r for r in load(True) if r.code == "tomato_pump")
    return Rule.model_validate(dict(row.model_dump(), decision="approved",
                                    source="https://example.invalid/test-only",
                                    evidence_sha256=[HASH],
                                    evidence_reason=dict(en="Test citation", hi="परीक्षण", mr="चाचणी")))


def client(name):
    return boto3.client(name, region_name="us-east-1", aws_access_key_id="TEST",
                        aws_secret_access_key="TEST")


def embedding(values=None):
    payload = dict(embedding=values if values is not None else [1.0]+[0.0]*1023)
    return {"body": BytesIO(json.dumps(payload).encode()), "contentType": "application/json"}


def decision(ids):
    tool = dict(toolUseId="call1", name="select_evidence", input=dict(ids=ids))
    return dict(stopReason="tool_use", output=dict(message=dict(role="assistant",
                content=[dict(toolUse=tool)])), usage=dict(inputTokens=50, outputTokens=12,
                totalTokens=62), metrics=dict(latencyMs=10))


class GroundingTests(unittest.TestCase):
    def setUp(self):
        self.rule = fixture_rule()
        self.rag = Grounding("us-east-1", "test.model", "unused")
        self.rag.runtime = MagicMock()
        self.rag.runtime.invoke_model.side_effect = lambda **kw: embedding()
        self.rag.runtime.converse.return_value = decision([self.rule.code])

    def assess(self):
        return self.rag.supported({self.rule.code: self.rule}, "water", {"FROST"}, [-1, 4])

    def test_aws_shapes_and_signed_worker(self):
        runtime = client("bedrock-runtime")
        self.rag.runtime = runtime
        f = Fixture(lang="en")
        self.addCleanup(f.db.db.close)
        weather = f.data["weather"]
        weather.update(source="FICTIONAL-TEST", hourly_forecast=[
            dict(time=(f.start+timedelta(hours=i)).isoformat(), temperature_c=1)
            for i in range(5)])
        traces = []

        def record(params, **kwargs):
            traces.append(json.dumps(params, default=str))

        runtime.meta.events.register("before-parameter-build.bedrock-runtime.*", record)
        with ExitStack() as stack:
            stub = stack.enter_context(Stubber(runtime))
            stub.add_response("invoke_model", embedding(), dict(
                modelId=TITAN, body=ANY, contentType="application/json", accept="application/json"))
            stub.add_response("converse", decision([self.rule.code]), dict(
                modelId="test.model", messages=ANY, system=ANY, toolConfig=ANY, inferenceConfig=ANY))
            stack.enter_context(patch("intelligence.api.load", return_value=[self.rule]))
            stack.enter_context(patch("intelligence.api.configured_retriever", return_value=self.rag))
            stack.enter_context(patch("intelligence.retrieval.grounding.nearest",
                                      return_value=[(HASH, TEXT)]))
            http = stack.enter_context(TestClient(create_app(KEY)))
            self.assertEqual(http.get("/healthz").status_code, 200)
            f.agent.advisor = Service("https://advisor.invalid", KEY, "advisor", http)
            frame = f.agent.process(f.event())
            self.assertEqual(frame["plan_version"], 1)
            task = f.data["plan"]["tasks"][0]
            self.assertEqual(task["action"], self.rule.action.en)
            self.assertIn("Test citation", task["reason"])
            self.assertEqual(task["required_resources"]["water_litres"], 1200)
            self.assertEqual(task["references"][0]["source"], self.rule.source)
            self.assertIn(TEXT, str(traces))
            for value in [f.farmer, f.farm, f.conv, f.plot, KEY, "budget_inr"]:
                self.assertNotIn(value, str(traces))
            stub.assert_no_pending_responses()

    def test_index_s3_and_transaction(self):
        s3 = client("s3")
        db = MagicMock()
        with Stubber(s3) as stub, patch("intelligence.ingestion.index.connect", return_value=db):
            stub.add_response("get_object", dict(Body=BytesIO(TEXT.encode()), VersionId="v1"),
                              dict(Bucket="fixture-bucket", Key=f"reviewed/{HASH}.txt"))
            count = index([self.rule, self.rule], "fixture-bucket", s3, self.rag.runtime,
                          "unused", now().date())
            self.assertEqual(count, 1)
            rows = db.cursor.return_value.__enter__.return_value.executemany.call_args.args[1]
            self.assertEqual(rows[0][:4], (HASH, TEXT, "v1", TITAN))
            self.assertEqual(len(json.loads(rows[0][4])), 1024)
            db.close.assert_called_once()
            stub.assert_no_pending_responses()

    def test_document_tampering_and_unversioned_objects(self):
        for text, version in [("altered", "v2"), (TEXT, "null")]:
            s3 = MagicMock()
            s3.get_object.return_value = dict(Body=BytesIO(text.encode()), VersionId=version)
            with self.assertRaises(ValueError):
                index([self.rule], "fixture-bucket", s3, self.rag.runtime, "unused", now().date())
        self.rag.runtime.invoke_model.assert_not_called()

    def test_invalid_vector(self):
        for values in [[1], [0]*1024, [float("nan")]*1024]:
            runtime = MagicMock()
            runtime.invoke_model.return_value = embedding(values)
            with self.assertRaises(ValueError):
                embed(runtime, TEXT)

    def test_offline_and_empty(self):
        self.assertIsNone(configured_retriever({}))
        with self.assertRaises(ValueError):
            configured_retriever({"ADVISOR_RETRIEVAL": "bedrock"})
        with patch("intelligence.api.configured_retriever") as provider:
            create_app(KEY, simulation=True)
            provider.assert_not_called()
        self.assertFalse(self.rag.supported({}, "general", set(), []))
        self.assertFalse(self.rag.supported({"x": load(True)[0]}, "water", set(), []))
        self.rag.runtime.invoke_model.assert_not_called()

    def test_no_passage_or_model_abstention(self):
        with patch("intelligence.retrieval.grounding.nearest", return_value=[]):
            self.assertFalse(self.assess())
            self.rag.runtime.converse.assert_not_called()
        with patch("intelligence.retrieval.grounding.nearest", return_value=[(HASH, TEXT)]):
            self.rag.runtime.converse.return_value = decision([])
            self.assertFalse(self.assess())

    def test_untrusted_model_or_database_cannot_add_actions(self):
        with patch("intelligence.retrieval.grounding.nearest", return_value=[(HASH, "altered")]):
            with self.assertRaises(EvidenceUnavailable):
                self.assess()
            self.rag.runtime.converse.assert_not_called()
        with patch("intelligence.retrieval.grounding.nearest", return_value=[(HASH, TEXT)]):
            for bad in [decision(["invented"]), decision([self.rule.code]*2), {"stopReason": "end_turn"}]:
                self.rag.runtime.converse.return_value = bad
                with self.assertRaises(EvidenceUnavailable):
                    self.assess()

    def test_outage_is_never_local_fallback(self):
        body = example(now())
        body["weather"]["source"] = "FICTIONAL-TEST"
        start = now()+timedelta(hours=3)
        body["risk"].update(expected_start=start.isoformat(),
                            expected_end=(start+timedelta(hours=4)).isoformat())
        body["weather"]["hourly_forecast"] = [
            dict(time=(start+timedelta(hours=i)).isoformat(), temperature_c=1) for i in range(5)]
        self.rag.runtime.invoke_model.side_effect = TimeoutError("sensitive detail")
        with patch("intelligence.api.load", return_value=[self.rule]), patch(
                "intelligence.api.configured_retriever", return_value=self.rag), TestClient(create_app(KEY)) as http:
            reply = http.post(PATH, json=body, headers=headers(body, PATH, KEY))
            self.assertEqual(reply.status_code, 503)
            self.assertTrue(reply.json()["error"]["retryable"])
            self.assertNotIn("sensitive detail", reply.text)
            self.assertIsNone(reply.json()["data"])
