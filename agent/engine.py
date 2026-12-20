from datetime import timedelta

from pydantic import AwareDatetime, TypeAdapter

from . import constraints, dialogue, planning
from .contracts import ID, Decision, Event, Resources, now, scenario_clock, uid
from .language import Words
from .store import sql
from .tools import Conflict, Router, Unavailable

date_time = TypeAdapter(AwareDatetime).validate_python


def require(ok):
    if not ok:
        raise PermissionError("mismatched service or job context")


def weather_inputs(weather):
    return tuple(
        weather.get(k) for k in ("source", "current", "hourly_forecast", "hazards", "change_codes")
    )


def fresh_weather(weather):
    """Apply the advisor's freshness window to cached plans and delayed responses too."""
    if not weather or weather.get("stale") is not False or not weather.get("source"):
        return False
    try:
        age = now() - date_time(weather.get("updated_at"))
    except ValueError:
        return False
    return (
        timedelta(0) <= age <= timedelta(hours=2)
        and (weather.get("current") or {}).get("temperature_c") is not None
    )


class Agent:
    def __init__(self, store, central, router, advisor=None, *, clock=None):
        self.clock = clock
        self.store, self.central, self.router, self.advisor = store, central, router, advisor

    def process(self, raw):
        e = raw if isinstance(raw, Event) else Event.model_validate(raw)
        handle = scenario_clock.set(self.clock)
        try:
            with self.store.lock(e.farmer_id):
                return Turn(self, e).run()
        finally:
            scenario_clock.reset(handle)


class Turn:
    def __init__(self, agent, e):
        self.agent, self.db, self.e = agent, agent.store, e
        self.follow, self.close, self.prefix = None, False, []
        self.pending_limits = None
        self.new_limits = None
        self.force = False
        self.input_version = None
        self.preview = {}
        self.choice = None
        self.answer_deadlines = []
        # Shared by the read-only copies of this turn used by model tools.
        self.answer_weather = []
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
        self.limits = self.db.limits(e)
        try:
            frame = self.dispatch()
        except constraints.Clarify as exc:
            frame = self.reply(self.w(str(exc)))
        except Unavailable:
            frame = self.reply(self.w("unavailable"))
        except Conflict:
            self.load()
            frame = None if self.closed else self.reply(self.w("changed"))
        if isinstance(self.agent.router, Router):
            frame = dialogue.personalize(self, frame, self.agent.router)
            if self.choice and frame and frame.get("references") and not self.force:
                frame = self.recheck(frame)
        return self.db.commit(
            e,
            self.work,
            frame,
            self.lang,
            self.follow,
            self.close,
            self.new_limits,
            self.pending_limits,
            clock=self.agent.clock,
        )

    def recheck(self, frame):
        """A multi-round model call can outlive a forecast, recommendation or approval."""
        before = (self.inc, self.res["version"])
        self.load()
        self.prefix = []
        if self.closed or before != (self.inc, self.res["version"]):
            return self.reply(self.w("closed" if self.closed else "changed"))
        weather = self.tool("weather")
        if not fresh_weather(weather) or weather["farm_id"] != self.e.farm_id:
            return self.reply(self.w("unknown"))
        if any(inputs != weather_inputs(weather) for inputs in self.answer_weather):
            return self.reply(self.w("changed"))
        if frame.get("plan_id"):
            plan = self.tool("plan")
            if (
                not plan
                or plan["incident_id"] != self.e.incident_id
                or (plan["plan_id"], plan["version"], plan["status"])
                != (frame["plan_id"], frame["plan_version"], "ACTIVE")
                or constraints.expired(plan)
            ):
                return self.reply(self.w("changed"))
        if any(date_time(d) <= now() for d in self.answer_deadlines):
            return self.reply(self.w("overdue"))
        return frame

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

    def route(self):
        router = self.agent.router
        reads = dialogue.Reads(self)

        def run():
            args = (self.msg["content"], self.history, self.lang)
            decision = (
                router.route(*args, reads=reads)
                if isinstance(router, Router)
                else router.route(*args)
            )
            return dict(decision=decision.model_dump(exclude_none=True), reads=reads.calls)

        stored = self.db.effect(
            uid(self.e.event_id, "route"), {"message_id": self.msg["message_id"]}, run
        )
        # Older workers stored the decision directly. Replay read arguments, never old answers.
        choice = Decision.model_validate(stored.get("decision", stored))
        if choice.intent == "answer" and not reads.calls:
            for call in stored.get("reads", []):
                reads.observe(call["name"], call["args"])
        if choice.style:
            self.lang = "hi" if choice.style == "hinglish" else choice.style
            self.w = Words(self.lang)
        elif reads.calls:
            self.lang = reads.language
            self.w = Words(self.lang)
        return choice, reads

    def dispatch(self):
        e = self.e
        self.load()
        if self.closed:
            if e.event_type == "FROST_RESOLVED":
                self.close = True
                return self.reply(self.w("closed"))
            return None  # A queued old turn cannot create another terminal reply.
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
                choice, reads = self.route()
                self.choice = choice
                intent = choice.intent
                topic = choice.topic
                if intent == "answer":
                    return reads.answer()
                if intent in ("change", "preview", "replan", "reset"):
                    result = self.request(choice)
                    if result:
                        return result
                    intent = "preview" if intent == "preview" else "auto"
                if intent == "resources":
                    return self.reply(self.w.resource(self.res["resources"]))
                if intent in ("help", "clarify"):
                    # A short, labelled general answer from the local model, when the router made one.
                    general = getattr(self.agent.router, "general", None) if intent == "help" else None
                    return self.reply(general or self.w(intent))
        return self.resolve(intent, topic)

    def resolve(self, intent, topic):
        e = self.e
        if e.event_type == "FOLLOWUP_DUE" and not self.due():
            return
        if not self.inc and intent in ("auto", "plan", "explain"):
            return self.reply(self.w("none")) if self.msg else None
        weather = self.tool("weather")
        if weather:
            require(weather["farm_id"] == e.farm_id)
            if weather.get("source") == "SIMULATION":
                self.prefix.append("[" + self.w("simulation") + "]")
        if intent == "weather":
            return self.reply(
                self.w.weather(weather) if fresh_weather(weather) else self.w("unknown")
            )
        risk = self.tool("risk")
        if risk:
            require(risk["farm_id"] == e.farm_id)
            if self.inc and risk["assessment_id"] != self.inc["assessment_id"]:
                raise Conflict()
            self.prefix.append(self.w.risk(risk, constraints.changes(risk, weather or {})))
        if not fresh_weather(weather):
            return self.reply(self.w("unknown"))
        if not risk or risk["severity"] == "UNKNOWN":
            return self.reply(self.w("evidence"))
        if intent == "risk":
            return self.reply(self.w.plot_risks(risk, self.farm()["plots"]))
        plan = self.tool("plan") if self.inc else None
        if plan:
            require(plan["incident_id"] == e.incident_id)
        if (
            self.input_version is not None
            and (not plan or plan["version"] != self.input_version)
            and not (plan and self.recover(plan))
        ):
            self.new_limits = None
            raise Conflict()
        current = (
            plan
            and plan["assessment_id"] == risk["assessment_id"]
            and plan["resource_version"] == self.res["version"]
            and plan["status"] == "ACTIVE"
        )
        evaluation = getattr(self.agent.advisor, "evaluation", False) is True
        pilot = evaluation and getattr(self.agent.advisor, "publish_grounded", False) is True
        if pilot and e.event_type == "FOLLOWUP_DUE":
            # A queued reminder may arrive after a new message, plan, or completion.
            if (
                not current
                or plan["version"] != e.payload.get("plan_version")
                or not any(
                    t["task_id"] == e.payload.get("task_id")
                    and t["status"] == "PENDING"
                    and date_time(t["deadline"]) > now()
                    for t in plan["tasks"]
                )
            ):
                return
        missed = constraints.expired(plan)
        if missed:
            self.prefix.append(self.w("overdue"))
        if (
            intent == "auto"
            and (not evaluation or pilot)
            and current
            and not missed
            and not self.force
            and e.event_type != "FOLLOWUP_DUE"
        ):
            if self.msg or self.recover(plan):
                self.schedule(plan)
            else:
                return
        if e.event_type == "FOLLOWUP_DUE" and (
            not current or not any(t["status"] == "PENDING" for t in plan["tasks"])
        ):
            return
        if (
            intent in ("plan", "explain")
            and not current
            and not (evaluation and intent == "explain")
        ):
            return self.reply(self.w("none"))
        frozen = None
        if evaluation:
            if not self.inc:
                return self.reply(self.w("evidence"))
            frozen = self.tool("snapshot")
            if (
                frozen["assessment_id"] != risk["assessment_id"]
                or frozen["revision"] != self.inc["revision"]
                or frozen["resources"] != self.res
                or frozen["plan"] != plan
                or frozen["weather"] != weather
                or frozen["risk"] != risk
            ):
                raise Conflict()
            farm = frozen
        else:
            farm = self.farm()
        plots = farm["plots"]
        location = farm.get("location") or self.profile["location"]
        affected = constraints.affected_plots(farm, risk)
        if not affected:
            return self.reply(self.w("evidence"))
        snapshot = dict(
            mode="guidance" if intent == "guidance" else "plan",
            preview=intent == "preview",
            constraints=self.limits,
            expired_task_ids=missed,
            change_codes=constraints.changes(risk, weather),
            topic=topic,
            language=self.lang,
            plots=affected,
            location={k: location.get(k) for k in ("state", "district")},
            resources=dict(self.res, resources={**self.res["resources"], **self.preview}),
            weather=weather,
            risk=risk,
            previous_tasks=plan["tasks"] if plan else [],
        )
        if pilot:
            snapshot["publication"] = dict(frozen["publication"], event_id=e.event_id)
        if not all(snapshot["location"].values()):
            return self.reply(self.w("evidence"))
        if (
            self.e.event_type == "FROST_ESCALATED"
            and "FROST_ESCALATED" not in snapshot["change_codes"]
        ):
            snapshot["change_codes"].append("FROST_ESCALATED")
        missing = [p for p in affected if not p["crop"] or not p["growth_stage"]]
        if missing:
            return self.reply(
                self.w("missing") + " " + ", ".join(self.w.plot_name(p) for p in missing)
            )
        if self.limits.get("finish_by") and date_time(self.limits["finish_by"]) <= now():
            return self.reply(self.w("time_up"))
        if (
            current
            and (not evaluation or pilot)
            and intent not in ("guidance", "preview")
            and not missed
            and (not self.force or self.recover(plan))
        ):
            if self.force:
                self.schedule(plan)
            return self.describe(plan, plots, snapshot)
        if missed and intent in ("plan", "explain"):
            return self.reply(self.w("request_replan"))
        if not self.agent.advisor:
            return self.reply(self.w("evidence"))
        if evaluation and intent == "explain":
            previous = next((m for m in reversed(self.history) if m.get("references")), None)
            index = (self.choice.task_number or 1) - 1
            if not previous or not 0 <= index < len(previous["references"]):
                return self.reply(self.w("which_task"))
            ref = previous["references"][index]
            if not ref.get("grounding"):
                return self.reply(self.w("evidence"))
            audit = self.agent.advisor.evidence(e, snapshot, ref["grounding"])
            if audit["status"] != "current":
                return self.reply("[SIMULATION / HISTORICAL] " + self.w("changed"))
            return self.reply("[SIMULATION] " + audit["reason"], refs=[ref])
        raw = self.agent.advisor.advise(e, snapshot)
        if raw is None:
            return self.reply(self.w("no_fit") if self.limits or missed else self.w("evidence"))
        try:
            proposal = planning.select(raw, snapshot)
        except (ValueError, KeyError, TypeError):
            return self.reply(self.w("no_fit") if self.limits or missed else self.w("evidence"))
        # The advisor call can outlive the snapshot, including on a read-only preview.
        self.load()
        if (
            self.closed
            or (self.inc and self.inc["assessment_id"] != risk["assessment_id"])
            or self.res["version"] != snapshot["resources"]["version"]
        ):
            raise Conflict()
        latest = self.tool("weather")
        if not fresh_weather(latest) or latest["farm_id"] != e.farm_id:
            return self.reply(self.w("unknown"))
        if weather_inputs(latest) != weather_inputs(weather):
            raise Conflict()
        if evaluation:
            if self.tool("snapshot") != frozen:
                raise Conflict()
            if not all(
                ref.get("grounding") for task in proposal["tasks"] for ref in task["references"]
            ):
                return self.reply(self.w("evidence"))
            for task in raw["tasks"]:
                ref = task["references"][0]["grounding"]
                if self.agent.advisor.evidence(e, snapshot, ref, task)["status"] != "current":
                    return self.reply(self.w("changed"))
            # Phase 2 remains read-only. Only the isolated pilot permits an automatic PUT.
            if not pilot:
                return self.describe(proposal, plots, snapshot, published=False)
        if intent in ("guidance", "preview"):
            return self.describe(proposal, plots, snapshot, published=False)
        if intent != "auto":
            raise PermissionError("read-only workflow")
        if current and all(plan.get(k) == v for k, v in proposal.items()):
            return self.describe(plan, plots, snapshot)
        body = planning.build(e, snapshot, plan, proposal)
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

    def farm(self):
        farm = self.tool("farm")
        require(farm["farmer_id"] == self.e.farmer_id and farm["farm_id"] == self.e.farm_id)
        return farm

    def request(self, choice):
        needs_plan = choice.feedback or choice.cheaper
        if not self.inc and (needs_plan or choice.intent in ("reset", "replan")):
            return self.reply(self.w("none"))
        plan = self.tool("plan") if needs_plan else None
        if plan:
            require(plan["incident_id"] == self.e.incident_id)
            if plan["status"] != "ACTIVE":
                return self.reply(self.w("none"))

        def bind():
            # A task number is meaningful only within the revision the farmer saw.
            last = next((m for m in reversed(self.history) if m.get("plan_id")), None)
            if (
                plan
                and last
                and (last["plan_id"] != plan["plan_id"] or last["plan_version"] != plan["version"])
            ):
                raise constraints.Clarify("changed")
            if plan and (
                plan["resource_version"] != self.res["version"]
                or plan["assessment_id"] != self.inc["assessment_id"]
            ):
                raise constraints.Clarify("changed")
            return {
                "limits": constraints.limits_for(choice, plan, self.limits, self.e.timestamp),
                "plan_version": plan["version"] if plan else None,
            }

        bound = (
            bind()
            if choice.intent == "preview"
            else self.db.effect(
                uid(self.e.event_id, "limits"), {"message": self.msg["message_id"]}, bind
            )
        )
        limits = bound["limits"]
        self.input_version = bound["plan_version"]
        values = constraints.proposed_values(choice, self.res["resources"])
        if choice.intent == "preview":
            self.limits = limits
            self.preview = values
            self.prefix.append(self.w("preview") + " " + self.w.resource(values))
            return
        if choice.intent == "change":
            diff = {k: v for k, v in values.items() if self.res["resources"].get(k) != v}
            if diff:
                return self.propose(
                    diff,
                    dict(
                        limits=limits,
                        previous=self.limits,
                        relative=bool(choice.workers_delta),
                        plan_version=self.input_version,
                    ),
                )
            if limits == self.limits:
                return self.reply(self.w("same"))
        self.force = True
        self.new_limits = self.limits = limits
        if choice.intent == "reset":
            self.prefix.append(self.w("reset"))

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
        explain = self.choice and self.choice.intent == "explain"
        if explain and self.choice.task_number:
            pending = [t for t in pending if t["priority"] == self.choice.task_number]
            if not pending:
                return self.reply(self.w("which_task"))
        self.answer_deadlines.extend(t["deadline"] for t in pending)
        self.answer_weather.append(weather_inputs(snapshot["weather"]))
        sources = list(dict.fromkeys(r["source"] for t in pending for r in t["references"]))
        details = self.w.summary(plan, pending, snapshot, explain)
        if sources and not explain:
            details += "\n" + self.w("grounded") + " — " + ", ".join(sources)
        return self.reply(
            details,
            plan if published else None,
            [r for t in pending for r in t["references"]],
        )

    def propose(self, change, bundle=None):
        e = self.e
        if all(self.res["resources"].get(k) == v for k, v in change.items()):
            return self.reply(self.w("same"))
        self.pending_limits = bundle
        details = self.w.limits(bundle["limits"]) if bundle else ""
        return dict(
            type="CONFIRMATION_REQUEST",
            message_id=uid(e.event_id, "reply"),
            conversation_id=e.conversation_id,
            confirmation_id=uid(e.event_id, "approval"),
            content=self.w("confirm") + " " + self.w.resource(change) + details,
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
        require(bool(change))
        bundle = self.db.limits(e, cid)
        body = dict(
            change,
            resource_version=prompt["resource_version"],
            confirmation_id=cid,
            source="farmer_confirmed",
        )

        def update():
            if date_time(prompt["expires_at"]) <= now():
                return {"expired": True}
            if bundle and bundle["previous"] != self.limits:
                return {"expired": True}
            if bundle.get("plan_version") is not None:
                current = self.tool("plan")
                if (
                    not current
                    or current["version"] != bundle["plan_version"]
                    or current["incident_id"] != e.incident_id
                ):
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
            if self.closed or bundle.get("relative") or bundle.get("plan_version") is not None:
                return self.reply(self.w("closed" if self.closed else "changed"))
            return self.propose(change, bundle)
        self.load()
        if self.closed:
            return self.reply(self.w("closed"))
        if change.get("pump_available") is False:
            self.prefix.append(
                {
                    "en": "Pump unavailable. Pump work is excluded.",
                    "hi": "पंप उपलब्ध नहीं है। पंप वाला काम हटाया गया है।",
                    "mr": "पंप उपलब्ध नाही. पंपाचे काम वगळले आहे.",
                }.get(self.lang, "Pump unavailable.")
            )
        if bundle and self.inc:
            self.new_limits = self.limits = bundle["limits"]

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
        if getattr(self.agent.advisor, "publish_grounded", False) is True and self.db.row(
            "SELECT 1 FROM m2_threads WHERE conversation=? AND last_seq<>?",
            e.conversation_id,
            row[0],
        ):
            return False
        if date_time(row[1]) > now():
            raise RuntimeError("early reminder")
        return not self.db.row(
            """SELECT 1 FROM m2_messages WHERE conversation=? AND seq>?
                              AND kind IN ('USER_MESSAGE','CONFIRMATION_RESPONSE')""",
            e.conversation_id,
            row[0],
        )
