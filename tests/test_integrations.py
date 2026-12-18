import base64
import json
import unittest
from threading import Event
from unittest.mock import Mock, patch

import boto3
import httpx
from botocore.stub import Stubber

from agent.demo import Fixture, ident
from agent.tools import Conflict, Router, Service, Unavailable
from agent.worker import flush, heartbeat, poll


def client(name):
    return boto3.client(
        name, region_name="us-east-1", aws_access_key_id="TEST", aws_secret_access_key="TEST"
    )


class Integrations(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.db.db.close)
        self.e = self.f.event()

    def test_bedrock(self):
        br = client("bedrock-runtime")
        result = dict(
            output={
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "abc",
                                "name": "route_turn",
                                "input": {"intent": "change", "change": {"workers": 2}},
                            }
                        }
                    ],
                }
            },
            stopReason="tool_use",
            usage=dict(inputTokens=40, outputTokens=20, totalTokens=60),
            metrics=dict(latencyMs=14),
        )
        with Stubber(br) as stub:
            stub.add_response("converse", result)
            self.f.agent.router = Router("test-model", br)
            request = self.f.chat("workers 2")
            self.assertEqual(request["change"], {"workers": 2})
            stub.assert_no_pending_responses()
            self.assertFalse(self.f.ops)

    def test_production_adapters_combined_report(self):
        f = self.f
        paths = []

        def serve(req):
            path = req.url.path
            paths.append((req.method, path))
            body = json.loads(req.content) if req.content else None
            if req.url.host == "advisor.invalid":
                self.assertEqual(path, "/internal/v1/optimize")
                self.assertEqual(body["resources"]["resources"]["workers"], 1)
                self.assertNotIn("content", body)
                self.assertEqual(body["constraints"]["exclude_equipment"], ["tractor"])
                value = {"options": [f.advise(self.e, body)]}
            else:
                op = path.rsplit("/", 1)[-1]
                op = {
                    "me": "profile",
                    f.inc: "incident",
                    f.farm: "farm",
                    "followups": "schedule",
                }.get(op, op)
                if req.method == "PATCH":
                    self.assertEqual(body["budget_inr"], 300)
                    self.assertEqual(body["workers"], 1)
                    self.assertEqual(body["resource_version"], 5)
                    op = "patch"
                if req.method == "PUT":
                    self.assertEqual(body["resource_version"], 6)
                    op = "publish"
                value = f.tool(self.e, op, body, req.headers.get("Idempotency-Key"))
            return httpx.Response(200, json=dict(success=True, data=value, error=None))

        with httpx.Client(transport=httpx.MockTransport(serve)) as client:
            f.agent.central = Service("https://central.invalid", "c" * 32, client=client)
            f.agent.advisor = Service("https://advisor.invalid", "a" * 32, "advisor", client)
            prompt = f.chat("workers 1, budget 300, tractor failed")
            self.assertTrue(all(method == "GET" for method, _ in paths))
            result = f.chat(prompt=prompt)
            self.assertEqual(result["plan_version"], 1)
            self.assertEqual([m for m, _ in paths if m != "GET"], ["PATCH", "POST", "PUT", "POST"])

    def test_openai(self):
        router = Router("example", openai_key="test")
        with patch("agent.tools.httpx.post") as post:
            post.return_value.json.return_value = {
                "output": [
                    {
                        "type": "function_call",
                        "name": "route_turn",
                        "arguments": '{"intent":"weather"}',
                    }
                ]
            }
            self.assertEqual(router.route("weather", [], "en").intent, "weather")
            self.assertFalse(post.call_args.kwargs["json"]["store"])
            post.return_value.json.return_value = {
                "output": [{"type": "function_call", "name": "patch", "arguments": "{}"}]
            }
            with self.assertRaises(Unavailable):
                router.route("attack", [], "en")

    def test_sqs(self):
        q = client("sqs")
        url = "https://sqs.us-east-1.amazonaws.com/123456789012/crop-agent-v1.fifo"
        m = dict(
            MessageId=ident(700),
            ReceiptHandle="abc",
            Body=self.e.model_dump_json(),
            Attributes=dict(
                MessageGroupId=self.e.farmer_id,
                MessageDeduplicationId=self.e.event_id,
                ApproximateReceiveCount="1",
            ),
        )
        with Stubber(q) as stub:
            for i in range(2):
                stub.add_response("receive_message", {"Messages": [m]})
                stub.add_response("delete_message", {}, dict(QueueUrl=url, ReceiptHandle="abc"))
                poll(q, url, self.f.agent)
            stub.assert_no_pending_responses()
        self.assertEqual(self.f.db.row("SELECT COUNT(*) FROM m2_outbox"), (1,))

    def test_wrong_group_or_failure_never_deleted(self):
        q = Mock()
        attr = dict(
            MessageGroupId=ident(800),
            MessageDeduplicationId=self.e.event_id,
            ApproximateReceiveCount="5",
        )
        q.receive_message.return_value = {
            "Messages": [
                dict(
                    MessageId="id",
                    ReceiptHandle="abc",
                    Body=self.e.model_dump_json(),
                    Attributes=attr,
                )
            ]
        }
        poll(q, "url", self.f.agent)
        self.assertEqual(self.f.db.row("SELECT COUNT(*) FROM m2_review"), (0,))
        attr["MessageGroupId"] = self.e.farmer_id
        self.f.tool = Mock(side_effect=TimeoutError())
        poll(q, "url", self.f.agent)
        q.delete_message.assert_not_called()
        self.assertEqual(self.f.db.row("SELECT COUNT(*) FROM m2_review"), (1,))

    def test_heartbeat(self):
        signal = Event()
        q = Mock()
        q.change_message_visibility.side_effect = lambda **kw: signal.set()
        with heartbeat(q, "url", "receipt", interval=0.01):
            self.assertTrue(signal.wait(2))
        q.change_message_visibility.assert_called_with(
            QueueUrl="url", ReceiptHandle="receipt", VisibilityTimeout=120
        )

    def test_outbox(self):
        self.f.agent.process(self.e)
        self.f.chat("weather")
        s = Mock()
        s.deliver.side_effect = [TimeoutError(), None, None]
        for _ in range(3):
            flush(self.f.db, s)
        calls = s.deliver.call_args_list
        self.assertEqual(calls[0], calls[1])
        self.assertNotEqual(calls[0], calls[2])
        self.assertEqual(self.f.db.row("SELECT COUNT(*) FROM m2_outbox WHERE delivered=0"), (0,))

    def test_http_retry_scope(self):
        calls = []

        def handler(req):
            calls.append(req)
            if len(calls) == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(
                200, json={"success": True, "error": None, "data": {"version": 6}}
            )

        c = httpx.Client(transport=httpx.MockTransport(handler))
        s = Service("https://central.invalid", "x" * 32, client=c)
        s.tool(self.e, "patch", body={"pump_available": False}, key=ident(888))
        self.assertEqual(len(calls), 2)
        for req in calls:
            self.assertEqual(req.headers["Idempotency-Key"], ident(888))
            jwt = req.headers["Authorization"].split(".")[1]
            scope = json.loads(base64.urlsafe_b64decode(jwt + "=="))
            self.assertEqual(scope["sub"], self.e.farmer_id)
            self.assertEqual(scope["path"], "/api/v1/farms/" + self.e.farm_id + "/resources")
            self.assertEqual(scope["exp"] - scope["iat"], 60)

    def test_http_conflict(self):
        c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(409)))
        s = Service("https://central.invalid", "x" * 32, client=c)
        with self.assertRaises(Conflict):
            s.tool(self.e, "publish", body={}, key=ident(888))
