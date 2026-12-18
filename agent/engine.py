from datetime import timedelta

from pydantic import AwareDatetime, TypeAdapter

from . import planning
from .contracts import ID, Event, Resources, now, uid
from .language import Words
from .store import sql
from .tools import Conflict, Unavailable

date_time = TypeAdapter(AwareDatetime).validate_python


def require(ok):
    if not ok:
        raise PermissionError("mismatched service or job context")


class Agent:
    def __init__(self, store, central, router, advisor=None):
        self.store, self.central, self.router, self.advisor = store, central, router, advisor

    def process(self, raw):
        e = raw if isinstance(raw, Event) else Event.model_validate(raw)
        with self.store.lock(e.farmer_id):
            return Turn(self, e).run()


class Turn:
    def __init__(self, agent, e):
        self.agent, self.db, self.e = agent, agent.store, e
        self.follow, self.close, self.prefix = None, False, []
        self.work = e.event_id
        if e.event_type == "USER_MESSAGE":
            self.work = e.payload["message_id"]
        if e.event_type == "FROST_RESOLVED":
            self.work = uid(e.incident_id, "resolved")

    def tool(self, name, **kw):
        return self.agent.central.tool(self.e, name, **kw)

    def run(self):
        e = self.e
        if self.db.row(
            "SELECT 1 FROM m2_receipts WHERE event=? OR (farmer=? AND work_key=?)",
            e.event_id,
            e.farmer_id,
            self.work,
        ):
            return
        if self.db.row(
            "SELECT 1 FROM m2_receipts WHERE farmer=? AND position>=?", e.farmer_id, e.sequence
        ):
            self.db.review(e, "LATE_EVENT")
            return
        self.msg, self.history = self.db.context(e)
        self.profile = self.tool("profile")
        require(self.profile["farmer_id"] == e.farmer_id and e.farm_id in self.profile["farm_ids"])
        memory = self.db.row("SELECT language FROM m2_memory WHERE farmer=?", e.farmer_id)
        self.lang = (self.msg or {}).get("language") or (
            memory[0] if memory else self.profile["preferred_language"]
        )
        self.w = Words(self.lang)
        try:
            frame = self.dispatch()
        except Unavailable:
            frame = self.reply(self.w("unavailable"))
        except Conflict:
            self.load()
            frame = self.reply(self.w("closed") if self.closed else self.w("changed"))
        return self.db.commit(e, self.work, frame, self.lang, self.follow, self.close)

    def load(self):
        e = self.e
        self.inc = self.tool("incident") if e.incident_id else None
        self.closed = False
        if self.inc is not None:
            require(
                self.inc["farm_id"] == e.farm_id
                and self.inc["conversation_id"] == e.conversation_id
                and self.inc.get("incident_id", e.incident_id) == e.incident_id
            )
            self.closed = self.inc["status"] in ("CLOSED", "RESOLVED")
            require(self.closed or self.inc["status"] in ("ACTIVE", "OPEN"))
        elif e.incident_id:
            raise PermissionError("missing incident")
        self.res = self.tool("resources")
        require(self.res["farm_id"] == e.farm_id)

    def reply(self, text, plan=None, refs=None):
        e = self.e
        return dict(
            type="AGENT_MESSAGE",
            message_id=uid(e.event_id, "reply"),
            conversation_id=e.conversation_id,
            language=self.lang,
            content=" ".join(self.prefix + [text]),
            suggested_replies=[],
            actions=[],
            references=refs or [],
            plan_id=plan["plan_id"] if plan else None,
            plan_version=plan["version"] if plan else None,
        )

    def dispatch(self):
        e = self.e
        self.load()
        if self.closed:
            if e.event_type == "FROST_RESOLVED":
                self.close = True
                return self.reply(self.w("closed"))
            return self.reply(self.w("closed")) if self.msg else None
        if e.event_type == "FROST_RESOLVED":
            raise RuntimeError("awaiting closure in central system")
        if self.inc and "revision" in e.payload:
            if e.payload["revision"] < self.inc["revision"]:
                return
            if e.payload["revision"] > self.inc["revision"]:
                raise RuntimeError("central replica behind")
        if (
            e.event_type == "RESOURCE_UPDATED"
            and e.payload["resource_version"] > self.res["version"]
        ):
            raise RuntimeError("central replica behind")
        intent = "auto"
        topic = "general"
        if self.msg:
            if self.msg["type"] == "CONFIRMATION_RESPONSE":
                result = self.confirm()
                if result:
                    return result
                self.prefix.append(self.w("saved"))
            else:
                choice = self.agent.router.route(self.msg["content"], self.history, self.lang)
                intent = choice.intent
                topic = choice.topic
                if intent == "change":
                    return self.propose(choice.change.values_dict())
                if intent == "resources":
                    return self.reply(self.w.resource(self.res["resources"]))
                if intent == "help":
                    return self.reply(self.w("help"))
        if e.event_type == "FOLLOWUP_DUE" and not self.due():
            return
        if not self.inc and intent in ("auto", "plan"):
            return self.reply(self.w("none")) if self.msg else None
        weather = self.tool("weather")
        if weather:
            require(weather["farm_id"] == e.farm_id)
            if weather["source"] == "SIMULATION":
                self.prefix.append("[" + self.w("simulation") + "]")
        if intent == "weather":
            return self.reply(self.w.weather(weather) if weather else self.w("unknown"))
        risk = self.tool("risk")
        if risk:
            require(risk["farm_id"] == e.farm_id)
            if self.inc and risk["assessment_id"] != self.inc["assessment_id"]:
                raise Conflict()
            self.prefix.append(self.w.risk(risk))
        if not weather or weather["stale"] is not False:
            return self.reply(self.w.weather(weather) if weather else self.w("unknown"))
        if not risk or risk["severity"] == "UNKNOWN":
            return self.reply(self.w("evidence"))
        if intent == "risk":
            return self.reply("")
        plan = self.tool("plan") if self.inc else None
        if plan:
            require(plan["incident_id"] == e.incident_id)
        current = (
            plan
            and plan["assessment_id"] == risk["assessment_id"]
            and plan["resource_version"] == self.res["version"]
            and plan["status"] == "ACTIVE"
        )
        if intent == "auto" and current and e.event_type != "FOLLOWUP_DUE":
            if self.msg or self.recover(plan):
                self.schedule(plan)
            else:
                return
        if e.event_type == "FOLLOWUP_DUE" and (
            not current or not any(t["status"] == "PENDING" for t in plan["tasks"])
        ):
            return
        if intent == "plan" and not current:
            return self.reply(self.w("none"))
        farm = self.tool("farm")
        require(farm["farmer_id"] == e.farmer_id and farm["farm_id"] == e.farm_id)
        plots = farm["plots"]
        location = farm.get("location") or self.profile["location"]
        affected = {
            p["plot_id"]
            for p in risk["plot_assessments"]
            if p["risk_level"] in ("MODERATE", "HIGH", "CRITICAL")
        }
        if not affected:
            return self.reply(self.w("evidence"))
        snapshot = dict(
            mode="guidance" if intent == "guidance" else "plan",
            topic=topic,
            language=self.lang,
            plots=[
                {
                    k: p.get(k)
                    for k in (
                        "plot_id",
                        "area_acres",
                        "crop",
                        "variety",
                        "growth_stage",
                        "sowing_date",
                        "soil_type",
                    )
                }
                for p in plots
                if p["plot_id"] in affected
            ],
            location={k: location.get(k) for k in ("state", "district")},
            resources=self.res,
            weather=weather,
            risk=risk,
            previous_tasks=plan["tasks"] if plan else [],
        )
        if (
            not all(snapshot["location"].values())
            or not snapshot["plots"]
            or not all(p["growth_stage"] for p in snapshot["plots"])
        ):
            return self.reply(self.w("evidence"))
        if current and intent != "guidance":
            return self.describe(plan, plots, snapshot)
        if not self.agent.advisor:
            return self.reply(self.w("evidence"))
        raw = self.agent.advisor.advise(e, snapshot)
        try:
            proposal = planning.validate(raw, snapshot)
        except (ValueError, KeyError, TypeError):
            return self.reply(self.w("evidence"))
        if intent == "guidance":
            return self.describe(proposal, plots, snapshot, published=False)
        body = planning.build(e, snapshot, plan, proposal)
        self.load()
        if (
            self.closed
            or self.inc["assessment_id"] != body["assessment_id"]
            or self.res["version"] != body["resource_version"]
        ):
            raise Conflict()
        key = uid(e.event_id, "publish")
        # Record intended revision before PUT, including when a receipt is lost.
        self.db.row_write(
            "INSERT INTO m2_publications VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
            key,
            body["plan_id"],
            body["expected_version"] + 1,
            body["assessment_id"],
        )
        plan = self.tool("publish", body=body, key=key)
        require(
            plan["incident_id"] == e.incident_id
            and plan["assessment_id"] == body["assessment_id"]
            and plan["resource_version"] == body["resource_version"]
            and plan["plan_id"] == body["plan_id"]
            and plan["version"] == body["expected_version"] + 1
            and plan["status"] == "ACTIVE"
        )
        self.schedule(plan)
        return self.describe(plan, plots, snapshot)

    def recover(self, plan):
        return self.db.row(
            "SELECT 1 FROM m2_publications WHERE id=? AND plan=? AND version=? AND assessment=?",
            uid(self.e.event_id, "publish"),
            plan["plan_id"],
            plan["version"],
            plan["assessment_id"],
        )

    def describe(self, plan, plots, snapshot, published=True):
        pending = [t for t in plan["tasks"] if t["status"] == "PENDING"]
        if pending and published:
            try:
                planning.validate(
                    dict(
                        tasks=pending,
                        estimated_cost_inr=plan["estimated_cost_inr"],
                        remaining_risks=plan["remaining_risks"],
                    ),
                    snapshot,
                )
            except (ValueError, KeyError, TypeError):
                return self.reply(self.w("evidence"))
        return self.reply(
            self.w.tasks(pending, plots),
            plan if published else None,
            [r for t in pending for r in t["references"]],
        )

    def propose(self, change):
        e = self.e
        if all(self.res["resources"].get(k) == v for k, v in change.items()):
            return self.reply(self.w("same"))
        return dict(
            type="CONFIRMATION_REQUEST",
            message_id=uid(e.event_id, "reply"),
            conversation_id=e.conversation_id,
            confirmation_id=uid(e.event_id, "approval"),
            content=self.w("confirm") + " " + self.w.resource(change),
            change=change,
            resource_version=self.res["version"],
            expires_at=(now() + timedelta(minutes=15)).isoformat(),
        )

    def confirm(self):
        import json

        e, msg = self.e, self.msg
        cid = msg["confirmation_id"]
        with self.db.tx() as c:
            rows = sql(
                c,
                """SELECT body FROM m2_messages WHERE conversation=? AND kind='CONFIRMATION_REQUEST'
                           AND seq<? ORDER BY seq DESC LIMIT 1""",
                (e.conversation_id, msg["seq"]),
            ).fetchone()
            prompt = json.loads(rows[0]) if rows else {}
            if prompt.get("confirmation_id") != cid:
                return self.reply(self.w("expired"))
            sql(
                c,
                "INSERT INTO m2_approvals VALUES(?,?,?) ON CONFLICT DO NOTHING",
                (cid, e.conversation_id, msg["message_id"]),
            )
            if (
                sql(c, "SELECT message FROM m2_approvals WHERE id=?", (cid,)).fetchone()[0]
                != msg["message_id"]
            ):
                return self.reply(self.w("expired"))
        if not msg["accepted"]:
            return self.reply(self.w("decline"))
        key = uid(cid, "patch")
        change = Resources.model_validate(prompt["change"]).values_dict()
        require(len(change) == 1)
        body = dict(
            change,
            resource_version=prompt["resource_version"],
            confirmation_id=cid,
            source="farmer_confirmed",
        )

        def update():
            if date_time(prompt["expires_at"]) <= now():
                return {"expired": True}
            saved = self.tool("patch", body=body, key=key)
            require(
                saved["farm_id"] == e.farm_id and saved["version"] == prompt["resource_version"] + 1
            )
            return {"version": saved["version"]}

        try:
            if self.db.effect(key, body, update).get("expired"):
                return self.reply(self.w("expired"))
        except Conflict:
            self.load()
            return self.reply(self.w("closed")) if self.closed else self.propose(change)
        self.load()
        if self.closed:
            return self.reply(self.w("closed"))

    def schedule(self, plan):
        e = self.e
        body = planning.reminder(plan, e.timestamp)
        if body:
            key = uid(plan["plan_id"], "follow:" + str(plan["version"]))
            result = self.db.effect(
                key,
                body,
                lambda: {
                    "id": TypeAdapter(ID).validate_python(
                        self.tool("schedule", body=body, key=key)["followup_id"]
                    )
                },
            )
            self.follow = result["id"], body["due_at"]

    def due(self):
        e = self.e
        row = self.db.row(
            "SELECT seq,due FROM m2_followups WHERE id=? AND conversation=? AND active=1",
            e.payload["followup_id"],
            e.conversation_id,
        )
        if not row or date_time(row[1]) != date_time(e.payload["due_at"]):
            return False
        if date_time(row[1]) > now():
            raise RuntimeError("early reminder")
        return not self.db.row(
            """SELECT 1 FROM m2_messages WHERE conversation=? AND seq>?
                              AND kind IN ('USER_MESSAGE','CONFIRMATION_RESPONSE')""",
            e.conversation_id,
            row[0],
        )
