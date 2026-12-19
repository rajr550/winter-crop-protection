"""Standalone synthetic S1, Member 3 and router for integration tests and CLI use."""

import argparse
import json
import sys
from contextlib import ExitStack
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from .commands import Commands
from .constraints import timestamp
from .contracts import Event, now, uid
from .engine import Agent
from .store import Store, accept, reserve
from .tools import Conflict, Service


def ident(n):
    return f"00000000-0000-4000-8000-{n:012d}"


class Fixture:
    def __init__(self, db=None, offset=0, lang="hi", router=None):
        self.db = db or Store()
        self.agent = Agent(self.db, self, router or Commands(), self)
        self.seq = 0

        def i(n):
            return ident(n + offset)

        self.farmer, self.farm, self.inc, self.conv = i(101), i(102), i(106), i(107)
        self.lang, self.ops, self.schedules = lang, {}, {}
        self.plot, self.deadline = i(104), (now() + timedelta(hours=2)).isoformat()
        self.start = now() + timedelta(hours=3)
        self.data = {
            "profile": dict(
                farmer_id=self.farmer,
                farm_ids=[self.farm],
                preferred_language=lang,
                location=dict(district="Jaipur", state="Rajasthan"),
            ),
            "farm": dict(
                farm_id=self.farm,
                farmer_id=self.farmer,
                total_area_acres=7,
                plots=[
                    dict(plot_id=i(103), area_acres=4, crop="Wheat", growth_stage="Vegetative"),
                    dict(plot_id=self.plot, area_acres=3, crop="Tomato", growth_stage="Fruiting"),
                ],
            ),
            "incident": dict(
                incident_id=self.inc,
                conversation_id=self.conv,
                farm_id=self.farm,
                assessment_id=i(105),
                revision=1,
                status="ACTIVE",
            ),
            "risk": dict(
                farm_id=self.farm,
                assessment_id=i(105),
                severity="HIGH",
                hazard_type="FROST",
                expected_start=self.start.isoformat(),
                expected_end=(self.start + timedelta(hours=4)).isoformat(),
                plot_assessments=[
                    dict(plot_id=i(103), risk_level="LOW"),
                    dict(plot_id=self.plot, risk_level="HIGH"),
                ],
            ),
            "weather": dict(
                farm_id=self.farm,
                current=dict(temperature_c=8.5),
                stale=False,
                source="SIMULATION",
                updated_at=now().isoformat(),
            ),
            "resources": dict(
                farm_id=self.farm,
                version=5,
                resources=dict(
                    pump_available=True,
                    water_litres=8000,
                    workers=3,
                    budget_inr=4000,
                    electricity_hours=4,
                    protective_cover_acres=2,
                ),
            ),
            "plan": None,
        }
        self.offset = offset

    def event(self, kind="FROST_DETECTED", payload=None):
        self.seq += 1
        e = Event(
            schema_version="1.0",
            event_id=ident(108 + self.offset) if self.seq == 1 else str(uuid4()),
            event_type=kind,
            farmer_id=self.farmer,
            farm_id=self.farm,
            incident_id=self.inc,
            conversation_id=self.conv,
            assessment_id=self.data["risk"]["assessment_id"],
            severity=self.data["risk"]["severity"],
            affected_plots=[self.plot],
            timestamp=now(),
            sequence=self.seq,
            payload=payload or {"revision": self.data["incident"]["revision"]},
        )
        with self.db.tx() as c:
            reserve(c, e)
        return e

    def inbound(self, text=None, prompt=None, yes=True):
        mid = str(uuid4())
        e = self.event("USER_MESSAGE", dict(message_id=mid))
        frame = dict(message_id=mid, conversation_id=self.conv, incident_id=self.inc)
        if prompt:
            frame.update(
                type="CONFIRMATION_RESPONSE",
                confirmation_id=prompt["confirmation_id"],
                accepted=yes,
            )
        else:
            frame.update(type="USER_MESSAGE", content=text, language=self.lang)
        with self.db.tx() as c:
            accept(c, e, frame)
        return e

    def chat(self, *args, **kw):
        return self.agent.process(self.inbound(*args, **kw))

    def tool(self, e, name, body=None, key=None):
        if e.farmer_id != self.farmer:
            raise PermissionError()
        if key in self.ops:
            old, result = self.ops[key]
            if old != body:
                raise Conflict()
            return deepcopy(result)
        if name in self.data:
            return deepcopy(self.data[name])
        if self.data["incident"]["status"] != "ACTIVE":
            raise Conflict()
        res, plan = self.data["resources"], self.data["plan"]
        if name == "patch":
            if res["version"] != body["resource_version"]:
                raise Conflict()
            res["resources"].update({k: v for k, v in body.items() if k in res["resources"]})
            res["version"] += 1
            result = res
        elif name == "publish":
            if (
                body["expected_version"] != (plan["version"] if plan else 0)
                or body["assessment_id"] != self.data["risk"]["assessment_id"]
                or body["resource_version"] != res["version"]
            ):
                raise Conflict()
            result = deepcopy(body)
            result["version"] = result.pop("expected_version") + 1
            self.data["plan"] = result
        elif name == "schedule":
            result = {"followup_id": uid(key, "schedule")}
            self.schedules[result["followup_id"]] = body
        else:
            raise ValueError(name)
        self.ops[key] = deepcopy((body, result))
        return deepcopy(result)

    def advise(self, e, data):
        if data["weather"]["source"] != "SIMULATION":
            raise ValueError("fixture is simulation only")
        # Synthetic service exercises the same validation and publication path as HTTP.
        caps = data["resources"]["resources"]
        limits = data["constraints"]
        levels = {p["plot_id"]: p["risk_level"] for p in data["risk"]["plot_assessments"]}
        ordered = sorted(
            data["plots"],
            key=lambda p: ("CRITICAL", "HIGH", "MODERATE").index(levels[p["plot_id"]]),
        )
        end = min(
            timestamp(self.deadline),
            timestamp(limits.get("finish_by", self.deadline)),
            timestamp(data["risk"]["expected_end"]),
        )
        lang = ("en", "hi", "mr").index(data["language"])
        banned = set(data["expired_task_ids"]) | {
            x["task_id"] for x in limits.get("excluded_tasks", [])
        }
        banned.update(t["task_id"] for t in data["previous_tasks"] if t["status"] != "PENDING")
        tasks = []
        budget = min(caps["budget_inr"], limits.get("cost_below_inr", float("inf")) - 0.01)
        spent = 0
        for plot in ordered:
            pid = plot["plot_id"]
            variants = [
                (
                    ("Verify the water supply", "पानी की उपलब्धता जाँचें", "पाणीपुरवठा तपासा"),
                    {"pump_available": True, "workers": 1, "electricity_hours": 0.5},
                    100,
                ),
                (
                    ("Check the available cover area", "आवरण का क्षेत्र जाँचें", "आच्छादनाचे क्षेत्र तपासा"),
                    {"protective_cover_acres": 0.5, "workers": 1},
                    50,
                ),
                (
                    ("Review the local advisory", "स्थानीय सलाह की समीक्षा करें", "स्थानिक सूचना तपासा"),
                    {},
                    0,
                ),
                (
                    ("Check the saved crop details", "फसल की जानकारी जाँचें", "पिकाची माहिती तपासा"),
                    {},
                    0,
                ),
            ]
            for names, required, cost in variants:
                if required.get("pump_available") and not (
                    caps["pump_available"] and caps["water_litres"] and not tasks
                ):
                    continue
                if any(
                    sum(task["required_resources"].get(k, 0) for task in tasks) + v > caps[k]
                    for k, v in required.items()
                    if k != "pump_available"
                ):
                    continue
                task_id = uid(pid, names[0])
                if task_id in banned or cost + spent > budget:
                    continue
                action = names[lang]
                evidence = dict(
                    source="SIMULATION ONLY",
                    **data["location"],
                    crop=plot["crop"],
                    stage=plot["growth_stage"],
                    published=now().date().isoformat(),
                    reviewed=True,
                    equipment=["pump"] if required.get("pump_available") else [],
                    action=action,
                )
                tasks.append(
                    dict(
                        task_id=task_id,
                        plot_id=pid,
                        action=action,
                        status="PENDING",
                        priority=len(tasks) + 1,
                        deadline=end.isoformat(),
                        reason=(
                            "Ranked by reported plot risk",
                            "खेत के जोखिम के अनुसार क्रम",
                            "शेताच्या धोक्यानुसार क्रम",
                        )[lang],
                        references=[evidence],
                        required_resources=required,
                    )
                )
                spent += cost
                break
        return dict(tasks=tasks, estimated_cost_inr=spent, remaining_risks=["SIMULATION ONLY"])


def chat_loop(f, process, show):
    """Run a terminal conversation with either direct or queued event handling."""
    f.data["risk"]["plot_assessments"][0]["risk_level"] = "MODERATE"
    f.data["farm"]["plots"][0]["growth_stage"] = "Seedling"
    show(process(f.event()))
    prompt = None
    print("weather / risk / plan / resources / why 1 / cheaper / task 1 failed / reset limits")
    print(
        "guidance water / guidance covers / guidance equipment / guidance timing / guidance priority"
    )
    print("water 2000, workers 2, budget 500 / power outage / covers 1 / time 40 min")
    print("what if pump failed / yes / no / quit")
    while True:
        try:
            t = input("> ").strip()
        except EOFError:
            break
        if t == "quit":
            break
        if not t or len(t) > 2000:
            continue
        if prompt and t.casefold() in ("yes", "no", "haan", "nahi", "हाँ", "नहीं", "होय", "नाही"):
            event = f.inbound(prompt=prompt, yes=t.casefold() in ("yes", "haan", "हाँ", "होय"))
            prompt = None
        else:
            event = f.inbound(t)
        frame = process(event)
        show(frame)
        if frame and frame["type"] == "CONFIRMATION_REQUEST":
            prompt = frame


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--lang", choices=["en", "hi", "mr"], default="en")
    p.add_argument("--chat", action="store_true")
    p.add_argument("--frames", action="store_true")
    p.add_argument(
        "--member3",
        action="store_true",
        help="Use the Member 3 planner over temporary, verified local HTTPS",
    )
    p.add_argument(
        "--allow-aws", action="store_true", help="Allow chargeable Bedrock use with --live-model"
    )
    p.add_argument(
        "--live-model", action="store_true", help="Use configured model with synthetic services"
    )
    args = p.parse_args()
    router = None
    if args.live_model:
        from .aws_runtime import CloudDisabled
        from .worker import model

        try:
            router = model(allow_aws=args.allow_aws)
        except CloudDisabled as exc:
            p.error(str(exc))
        except KeyError as exc:
            p.error(f"Set {exc.args[0]} before using --live-model. See README.md.")
        except ModuleNotFoundError as exc:
            p.error(f"Missing {exc.name}. Run python -m pip install -r requirements.txt.")
    f = Fixture(lang=args.lang, router=router)
    with ExitStack() as stack:
        stack.callback(f.db.db.close)
        if args.member3:
            path = str(Path(__file__).resolve().parents[1] / "agentic-intelligence")
            sys.path.insert(0, path)
            stack.callback(sys.path.remove, path)
            from intelligence.local_https import simulation_client

            client, key = stack.enter_context(simulation_client())
            f.agent.advisor = Service(str(client.base_url), key, "advisor", client=client)
            print("Member 3 advisor | signed local HTTPS | synthetic catalogue")
        run_demo(f, args)


def run_demo(f, args):
    router = f.agent.router
    print("SIMULATION | Synthetic farmer, weather, evidence and plans")
    if args.live_model and hasattr(router, "model"):
        print(f"Configured model: {router.model}. Only farmer text turns use the model.")
    else:
        print("Offline command parser. Use --live-model for free-form conversation.")

    def show(frame):
        if frame:
            print(
                json.dumps(frame, ensure_ascii=False, indent=2) if args.frames else frame["content"]
            )

    if args.chat:
        chat_loop(f, f.agent.process, show)
    else:
        show(f.agent.process(f.event()))
        if not f.data["plan"]:
            raise RuntimeError("No plan returned. Check advisor connectivity and evidence.")
        f.data["plan"]["version"] = 3  # simulate prior S1 revisions from the acceptance sheet
        prompt = f.chat(
            {"en": "pump failed", "hi": "मेरा पानी का पंप खराब हो गया है", "mr": "पंप बंद आहे"}[args.lang]
        )
        show(prompt)
        if not prompt or prompt["type"] != "CONFIRMATION_REQUEST":
            raise RuntimeError("model did not request approval")
        confirmed = f.inbound(prompt=prompt)
        show(f.agent.process(confirmed))
        assert f.agent.process(confirmed) is None
        assert f.data["resources"]["version"] == 6 and f.data["plan"]["version"] == 4
        print("Resources v5 -> v6 | Plan v3 -> v4 | Duplicate ignored")


if __name__ == "__main__":
    main()
