"""Standalone synthetic S1, Member 3 and router for integration tests and CLI use."""

import argparse
import json
import re
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from .contracts import Decision, Event, now, uid
from .engine import Agent
from .store import Store, accept, reserve
from .tools import Conflict


def ident(n):
    return f"00000000-0000-4000-8000-{n:012d}"


class Fixture:
    def __init__(self, db=None, offset=0, lang="hi", router=None):
        self.db = db or Store()
        self.agent = Agent(self.db, self, router or self, self)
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
        pump = data["resources"]["resources"]["pump_available"]
        action = (
            {"en": "Check the pump status", "hi": "पंप की स्थिति जाँचें", "mr": "पंपाची स्थिती तपासा"}
            if pump
            else {
                "en": "Review the local advisory without the pump",
                "hi": "पंप के बिना स्थानीय सलाह की समीक्षा करें",
                "mr": "पंपाशिवाय स्थानिक सूचना तपासा",
            }
        )[data["language"]]
        evidence = dict(
            source="SIMULATION ONLY",
            district="Jaipur",
            state="Rajasthan",
            crop="Tomato",
            stage="Fruiting",
            published=now().date().isoformat(),
            reviewed=True,
            action=action,
        )
        task = dict(
            task_id=uid(self.inc, action),
            plot_id=self.plot,
            action=action,
            status="PENDING",
            priority=1,
            deadline=self.deadline,
            reason="Simulation",
            references=[evidence],
            required_resources=dict(pump_available=True) if pump else {},
        )
        return dict(tasks=[task], estimated_cost_inr=0, remaining_risks=["SIMULATION ONLY"])

    def route(self, text, history, lang):
        t = text.lower().strip()
        if t in ("pump failed", "pump broken", "मेरा पानी का पंप खराब हो गया है", "पंप बंद आहे"):
            return Decision(intent="change", change={"pump_available": False})
        if re.fullmatch(r"workers [0-9]+", t):
            return Decision(intent="change", change={"workers": int(t.split()[1])})
        return Decision(
            intent={"मौसम": "weather", "हवामान": "weather", "योजना": "plan", "जोखिम": "risk"}.get(
                t, t if t in ("weather", "risk", "plan", "guidance", "resources") else "help"
            )
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--lang", choices=["en", "hi", "mr"], default="en")
    p.add_argument("--chat", action="store_true")
    p.add_argument("--frames", action="store_true")
    p.add_argument(
        "--live-model", action="store_true", help="Use configured model with synthetic services"
    )
    args = p.parse_args()
    router = None
    if args.live_model:
        from .worker import model

        router = model()
    f = Fixture(lang=args.lang, router=router)
    print("SIMULATION | Synthetic farmer, weather, evidence and plans")

    def show(frame):
        if frame:
            print(
                json.dumps(frame, ensure_ascii=False, indent=2) if args.frames else frame["content"]
            )

    event = f.event()
    show(f.agent.process(event))
    if args.chat:
        prompt = None
        print("weather / risk / plan / resources / pump failed / workers 2 / yes / no / quit")
        while True:
            try:
                t = input("> ").strip()
            except EOFError:
                break
            if t == "quit":
                break
            if not t or len(t) > 2000:
                continue
            if prompt and t in ("yes", "no", "हाँ", "नहीं", "होय", "नाही"):
                frame = f.chat(prompt=prompt, yes=t in ("yes", "हाँ", "होय"))
                prompt = None
            else:
                frame = f.chat(t)
            show(frame)
            if frame and frame["type"] == "CONFIRMATION_REQUEST":
                prompt = frame
    else:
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
