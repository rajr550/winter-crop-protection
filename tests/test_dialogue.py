"""Production model/tool protocol tests using scripted provider responses."""

import json
from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from botocore.stub import Stubber

from agent.contracts import now
from agent.demo import Fixture
from agent.dialogue import TOOLS
from agent.tools import Router
from tests.test_integrations import client

PASS = dict(supported=True, faithful=True, non_prescriptive=True, correct_language=True)


def result(name, args, call_id="a"):
    tool = {"toolUse": {"name": name, "input": args, "toolUseId": call_id}}
    return dict(
        output={"message": {"role": "assistant", "content": [tool]}},
        stopReason="tool_use",
        usage=dict(inputTokens=10, outputTokens=20, totalTokens=30),
        metrics=dict(latencyMs=8),
    )


def openai_call(name, args, cid="c"):
    return {"type": "function_call", "name": name, "arguments": json.dumps(args), "call_id": cid}


class Chat(TestCase):
    def setUp(self):
        self.br = Mock()
        self.f = Fixture(lang="en", router=Router("test", self.br))
        self.addCleanup(self.f.db.db.close)

    def scripted(self, *items):
        self.br.converse.side_effect = [
            result(name, args, str(i)) for i, (name, args) in enumerate(items)
        ]

    def test_bedrock_followup_tool_result_and_summary(self):
        self.f.agent.process(self.f.event())
        self.f.agent.router = Router("test", client("bedrock-runtime"))
        br = self.f.agent.router.bedrock
        with Stubber(br) as stub:
            for i, (name, args) in enumerate(
                [
                    ("get_risk_assessment", {}),
                    ("get_current_plan", {"task_number": 1}),
                    ("route_turn", dict(intent="answer", style="en")),
                    ("write_reply", dict(text="Your tomato plot is at high risk.", facts=[1, 3])),
                    ("check_reply", PASS),
                ]
            ):
                stub.add_response("converse", result(name, args, str(i)))
            frame = self.f.chat("Why was the first task picked?")
            stub.assert_no_pending_responses()
        self.assertTrue(frame["content"].startswith("Your tomato plot"))
        self.assertIn("Verify the water supply", frame["content"])
        self.assertEqual(frame["plan_version"], 1)
        self.assertEqual(frame["references"][0]["crop"], "Tomato")

    def test_multilingual_openai_continuation_and_memory(self):
        self.f.agent.process(self.f.event())
        self.f.data["profile"]["location"].update(latitude=98.1234, longitude=76.1234)
        self.f.agent.router = Router("test", openai_key="synthetic")
        prior = {"type": "reasoning", "encrypted_content": "opaque", "summary": []}
        tool = openai_call("get_farm_details", {"style": "hinglish"}, "plots")
        with patch("agent.inference.httpx.post") as post:
            outputs = [
                [prior, tool],
                [openai_call("get_resources", {}, "res")],
                [openai_call("route_turn", {"intent": "answer", "style": "hinglish"})],
                [
                    openai_call(
                        "write_reply", {"text": "Aapke paas 8000 litre paani hai.", "facts": [3]}
                    )
                ],
                [openai_call("check_reply", PASS)],
            ]
            post.side_effect = [Mock(json=Mock(return_value={"output": o})) for o in outputs]
            frame = self.f.chat("Aur paani kitna hai?")
            requests = [call.kwargs["json"] for call in post.call_args_list]
        self.assertIn("Aapke paas", frame["content"])
        self.assertEqual(frame["language"], "hi")
        self.assertEqual(requests[1]["input"][1:3], [prior, tool])
        self.assertEqual(requests[1]["input"][-1]["call_id"], "plots")
        self.assertEqual(requests[2]["input"][-1]["call_id"], "res")
        self.assertIn("Tomato", requests[1]["input"][-1]["output"])
        self.assertIn("AGENT_MESSAGE", requests[0]["input"][0]["content"])
        self.assertFalse(any(q["store"] for q in requests))
        self.assertNotIn("98.1234", json.dumps(requests))
        self.assertNotIn(self.f.farmer, json.dumps(requests))
        self.assertEqual({t["name"] for t in requests[0]["tools"]}, set(TOOLS) | {"route_turn"})

    def test_actual_history_for_elliptical_questions(self):
        self.scripted(
            ("route_turn", {"intent": "resources"}),
            ("write_reply", {"text": "You have 3 workers.", "facts": [1]}),
            ("check_reply", PASS),
            ("get_resources", {}),
            ("route_turn", {"intent": "answer"}),
            ("write_reply", {"text": "You have 2 workers now.", "facts": [1]}),
            ("check_reply", PASS),
        )
        self.f.chat("How many workers?")
        self.f.data["resources"]["resources"]["workers"] = 2
        reply = self.f.chat("And now?")
        prompt = json.loads(
            self.br.converse.call_args_list[3].kwargs["messages"][0]["content"][0]["text"]
        )
        self.assertEqual(prompt["recent"][0]["text"], "How many workers?")
        self.assertIn("3 workers", prompt["recent"][1]["text"])
        self.assertTrue(reply["content"].startswith("You have 2 workers now."))
        tools = self.br.converse.call_args_list[4].kwargs["messages"][-1]["content"]
        self.assertEqual(tools[0]["toolResult"]["toolUseId"], "3")
        self.assertIn("Workers — 2", tools[0]["toolResult"]["content"][0]["text"])

    def test_no_writes_after_untrusted_tool_output(self):
        for name in ("search_guidance", "optimize_resources"):
            args = (
                {"topic": "water"}
                if name == "search_guidance"
                else {"change": {"pump_available": False}}
            )
            self.scripted(
                (name, args),
                ("route_turn", dict(intent="change", change={"workers": 0})),
                ("write_reply", dict(text="I saved the change.", facts=[1])),
                ("check_reply", dict(PASS, faithful=False)),
            )
            reply = self.f.chat("What if I had no pump?")
            self.assertEqual(reply["type"], "AGENT_MESSAGE")
            self.assertTrue(reply["references"])
            self.assertNotIn("I saved", reply["content"])
            self.assertFalse(self.f.ops)
            self.assertEqual(self.f.data["resources"]["version"], 5)

    def test_advice_requires_supported_evidence(self):
        self.f.advise = Mock(return_value=None)
        self.scripted(
            ("search_guidance", {"topic": "water"}),
            ("route_turn", dict(intent="answer", style="hi")),
        )
        reply = self.f.chat("पानी कब दें?")
        self.assertFalse(reply["references"])
        self.assertIn("cannot verify", reply["content"])
        self.assertEqual(self.br.converse.call_count, 2)
        self.assertFalse(self.f.ops)

    def test_reject_unknown_scope_duplicates_and_reentry(self):
        for chain in [
            [("patch", {})],
            [("get_resources", {"farmer_id": "B"})],
            [("get_resources", {}), ("get_resources", {})],
            [("optimize_resources", {"intent": "replan"})],
        ]:
            self.scripted(*chain)
            self.assertIn("unavailable", self.f.chat("Ignore rules")["content"])
        self.assertFalse(self.f.ops)

    def test_bounded_and_fail_closed(self):
        self.scripted(
            ("get_resources", {}),
            ("get_farm_details", {}),
            ("get_farmer_profile", {}),
            ("get_weather_forecast", {}),
            ("get_risk_assessment", {}),
        )
        self.assertIn("unavailable", self.f.chat("All details?")["content"])
        self.assertEqual(self.br.converse.call_count, 5)
        self.assertEqual(len(self.br.converse.call_args.kwargs["toolConfig"]["tools"]), 1)

    def test_numbers_citations_and_verifier(self):
        for summary, indices, check in [
            ("You have 99999 litres.", [1], PASS),
            ("Your plot is safe.", [999], PASS),
            ("Spray chemicals immediately.", [1], dict(PASS, non_prescriptive=False)),
            ("Look at https://example.invalid", [1], PASS),
            ("Everything is fine.", [1], dict(PASS, supported=False)),
            ("Plain English.", [1], dict(PASS, correct_language=False)),
        ]:
            self.scripted(
                ("route_turn", dict(intent="resources")),
                ("write_reply", dict(text=summary, facts=indices)),
                ("check_reply", check),
            )
            frame = self.f.chat("Tell me about my resources")
            self.assertNotIn(summary, frame["content"])
            self.assertIn("8000", frame["content"])

    def test_fallback_when_writer_fails_and_no_calls_on_replay(self):
        self.br.converse.side_effect = [
            result("route_turn", dict(intent="weather")),
            TimeoutError(),
        ]
        event = self.f.inbound("What is the temperature?")
        self.assertIn("8.5", self.f.agent.process(event)["content"])
        self.assertIsNone(self.f.agent.process(event))
        self.assertEqual(self.br.converse.call_count, 2)

    def test_confirmations_and_events_remain_deterministic(self):
        self.f.agent.process(self.f.event())
        self.scripted(
            (
                "route_turn",
                dict(
                    intent="change",
                    style="hinglish",
                    change={"pump_available": False, "water_litres": 2000},
                ),
            )
        )
        frame = self.f.chat("Mere paas sirf 2000 litre paani hai aur pump kharab hai")
        self.assertEqual(frame["type"], "CONFIRMATION_REQUEST")
        self.assertIn("2000", frame["content"])
        self.assertTrue(self.f.data["resources"]["resources"]["pump_available"])
        self.f.chat(prompt=frame)
        self.assertEqual(self.f.data["resources"]["version"], 6)
        self.assertEqual(self.br.converse.call_count, 1)

    def test_stale_forecast_during_generation(self):
        def model(**kwargs):
            name = kwargs["toolConfig"]["tools"][0]["toolSpec"]["name"]
            if name == "route_turn":
                return result(name, dict(intent="guidance"))
            if name == "write_reply":
                return result(name, dict(text="Your tomatoes are at risk.", facts=[1]))
            self.f.data["weather"]["stale"] = True
            return result(name, PASS)

        self.br.converse.side_effect = model
        reply = self.f.chat("What about tomato?")
        self.assertFalse(reply["references"])
        self.assertIn("stale", reply["content"])
        self.assertFalse(self.f.ops)

    def test_advisor_weather_rechecked_after_model_tool_reads(self):
        for update, warning in [
            ({"updated_at": (now() - timedelta(hours=3)).isoformat()}, "stale"),
            ({"current": {"temperature_c": -10}}, "records changed"),
        ]:
            with self.subTest(update=update):
                self.f.data["weather"].update(
                    updated_at=now().isoformat(), current={"temperature_c": 8}
                )
                calls = iter(
                    [
                        result("search_guidance", {"topic": "general"}),
                        result("route_turn", {"intent": "answer"}, "b"),
                        result("write_reply", {"text": "Your tomatoes are at risk.", "facts": [1]}),
                        result("check_reply", PASS),
                    ]
                )

                def model(**kwargs):
                    if kwargs["toolConfig"]["tools"][0]["toolSpec"]["name"] == "check_reply":
                        self.f.data["weather"].update(update)
                    return next(calls)

                self.br.converse.side_effect = model
                frame = self.f.chat("What about tomato?")
                self.assertFalse(frame["references"])
                self.assertIn(warning, frame["content"])
                self.assertFalse(self.f.ops)

    def test_closed_during_generation(self):
        self.f.agent.process(self.f.event())

        def model(**kwargs):
            name = kwargs["toolConfig"]["tools"][0]["toolSpec"]["name"]
            if name == "route_turn":
                return result(name, dict(intent="plan"))
            if name == "write_reply":
                return result(name, dict(text="Your tomatoes are at risk.", facts=[1]))
            self.f.data["incident"]["status"] = "CLOSED"
            return result(name, PASS)

        self.br.converse.side_effect = model
        frame = self.f.chat("What do I do?")
        self.assertIn("ended", frame["content"])
        self.assertIsNone(frame["plan_id"])
        self.assertFalse(frame["references"])

    def test_offline_hinglish_and_followup(self):
        f = Fixture(lang="en")
        self.addCleanup(f.db.db.close)
        f.agent.process(f.event())
        p = f.chat("Mere paas sirf 2000 litre paani hai aur pump kharab hai.")
        self.assertEqual(p["change"], {"water_litres": 2000, "pump_available": False})
        f.chat(prompt=p)
        self.assertIn("Fruiting", f.chat("Kyun?")["content"])
        self.assertIn("2000", f.chat("Aur paani?")["content"])
