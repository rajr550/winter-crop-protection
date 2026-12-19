"""Deterministic pilot driver. All writes go through the actual services."""

import json
import secrets
from contextlib import ExitStack, contextmanager
from datetime import timedelta
from uuid import uuid4

import boto3
from agent import worker
from agent.commands import Commands
from agent.contracts import Event
from agent.engine import Agent
from agent.store import Store
from agent.tools import Service
from intelligence.api import create_app
from intelligence.local_tls import verified_client
from intelligence.retrieval.evaluation import Evaluation
from intelligence.retrieval.releases import install, publish, revoke
from moto import mock_aws

from services.central import delivery, domain, integration, publication, simulation
from services.central.api import app_for
from services.central.database import query
from services.central.demo import seed, token
from services.central.replay import step
from services.central.simulation import START
from test_phase2 import ROWS, Double, database


class Pilot:
    @contextmanager
    def running(self, models, *, power=True, rows=None, lang="hi", two_tomatoes=False):
        with database() as (engine, dsn), ExitStack() as stack:
            self.engine, self.stack, self.now = engine, stack, START
            integration.install(engine)
            self.index, reader = install(engine, dsn)
            publication.install(engine)
            self.release = publish(self.index, rows or ROWS[:3], models, START.date())
            with engine.begin() as c:
                seed(c, warning=False)  # Two synthetic identities only.
            password = secrets.token_hex(24)
            integration.grant_worker(engine, password)
            self.store = Store(
                "postgresql://pilot_worker:" + password + "@" + dsn.split("@")[1],
                initialized=True,
            )
            stack.callback(self.store.db.close)
            self.key = secrets.token_bytes(32)
            k1, k2 = secrets.token_hex(32), secrets.token_hex(32)
            self.app = app_for(engine, self.key, worker_key=k1, clock=lambda: self.now)
            self.http, self.gateway = stack.enter_context(verified_client(self.app))
            profile = domain.fixture("profile")
            profile = {
                k: profile[k] for k in ("location", "name", "preferred_language")
            }
            self.call(
                "/api/v1/farmers/me", "PUT", dict(profile, preferred_language=lang)
            )
            farm = domain.fixture("farm")
            plots = [
                {k: v for k, v in plot.items() if k != "plot_id"}
                for plot in farm["plots"]
            ]
            if two_tomatoes:
                plots[0] = dict(plots[1], area_acres=4)
            registered = self.call(
                "/api/v1/farms",
                "POST",
                dict(plots=plots, total_area_acres=7, location=profile["location"]),
                status=201,
            )
            self.farm = registered["farm_id"]
            self.res = f"/api/v1/farms/{self.farm}/resources"
            opt = f"/api/v1/farms/{self.farm}/monitoring-consent"
            self.call(opt, "POST", {}, account="B", status=404)
            assert self.call(opt, "POST", {})["monitoring"]
            if power:
                # Power availability is a separate trusted scenario input, not a balance.
                with engine.begin() as c:
                    query(
                        c,
                        "INSERT INTO pilot_power VALUES(:f,:start,:end)",
                        f=self.farm,
                        start=START,
                        end=START + timedelta(hours=24),
                    )
            self.advisor = Evaluation(reader, models, [self.farm])
            advisor = create_app(
                k2, simulation=True, clock=lambda: self.now, evaluation=self.advisor
            )
            local, _ = stack.enter_context(verified_client(advisor))
            self.central = Service(str(self.http.base_url), k1, client=self.http)
            self.agent = Agent(
                self.store,
                self.central,
                Commands(),
                Service(
                    str(local.base_url),
                    k2,
                    "advisor",
                    local,
                    evaluation=True,
                    publish_grounded=True,
                ),
                clock=lambda: self.now,
            )
            stack.enter_context(mock_aws())
            self.queue = boto3.client("sqs", region_name="us-east-1")
            self.url = self.queue.create_queue(
                QueueName="phase3.fifo", Attributes={"FifoQueue": "true"}
            )["QueueUrl"]
            self.sender = delivery.sqs_sender(self.queue, self.url)
            self.sockets = stack.enter_context(ExitStack())
            self.frames = []
            self.traffic = []
            self.http.event_hooks["response"].append(self.observe)
            yield self

    def observe(self, response):
        if response.status_code >= 400:
            print(
                "HTTP",
                response.status_code,
                response.request.method,
                response.request.url.path,
            )
        if response.request.method == "PUT" and response.request.url.path.endswith(
            "/plan"
        ):
            self.traffic.append(
                (response.status_code, json.loads(response.request.content))
            )

    def sql(self, statement, **params):
        with self.engine.connect() as c:
            return query(c, statement, **params).scalar()

    def call(self, path, method="GET", body=None, account="A", key=None, status=200):
        headers = {
            "Authorization": "Bearer " + token(self.key, account),
            "Idempotency-Key": key or str(uuid4()),
        }
        response = self.http.request(method, path, headers=headers, json=body)
        assert response.status_code == status, (path, response.text)
        return response.json()["data"]

    def connect(self):
        self.clients = []
        for name in ("A", "A", "B"):
            ticket = self.call("/api/v1/ws-ticket", "POST", account=name)["ticket"]
            self.clients.append(
                self.sockets.enter_context(
                    self.gateway.websocket_connect(
                        "/ws/v1?ticket=" + ticket,
                        headers={"origin": "http://localhost:5173"},
                    )
                )
            )

    def start(self, checkpoint=False):
        self.connect()
        # Onboarding is the first real PATCH, from unknown balances v1 to known v2.
        stock = domain.fixture("resources")["resources"]
        assert (
            self.call(self.res, "PATCH", dict(stock, resource_version=1))["version"]
            == 2
        )
        if checkpoint:
            assert (
                self.call(self.res, "PATCH", dict(resource_version=2, budget_inr=3900))[
                    "version"
                ]
                == 3
            )
            self.consume("RESOURCE_UPDATED", reply=False)
        result = step(self.engine, 0, "HIGH")
        assert result["notices"] == 1 and result["events"] == 1 + int(checkpoint)
        self.tid = str(result["conversation"])
        self.iid = str(
            self.sql("SELECT incident_id FROM conversations WHERE id=:t", t=self.tid)
        )
        self.path = f"/api/v1/incidents/{self.iid}/plan"
        self.history = f"/api/v1/conversations/{self.tid}/messages"
        assert self.call(self.path) is None
        assert len(self.call("/api/v1/notifications")["items"]) == 1
        self.call(self.path, account="B", status=404)
        self.sync("RISK_UPDATED")

    def sync(self, kind):
        assert delivery.dispatch(self.engine, "SOCKET", self.app.state.gateway.forward)
        assert (
            self.sql(
                "SELECT state FROM outbox_events WHERE destination='SOCKET' ORDER BY created_at DESC LIMIT 1"
            )
            == "SENT"
        )
        left, right = [peer.receive_json() for peer in self.clients[:2]]
        assert left == right and left["type"] == kind
        if kind == "PLAN_UPDATED":
            assert self.call(self.path)["version"] == left["version"]
        return left

    def submit(self, content, language="hi", accepted=None):
        frame = dict(
            conversation_id=self.tid, incident_id=self.iid, message_id=str(uuid4())
        )
        if accepted is None:
            frame.update(
                type="USER_MESSAGE", content=content, language=language, attachments=[]
            )
        else:
            frame.update(
                type="CONFIRMATION_RESPONSE", confirmation_id=content, accepted=accepted
            )
        self.clients[0].send_json(frame)
        ack = self.clients[0].receive_json()
        assert ack["type"] == "ACK", ack
        return frame

    def consume(self, kind, *, reply=True):
        assert delivery.dispatch(self.engine, "SQS", self.sender)
        batch = self.queue.receive_message(
            QueueUrl=self.url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=0,
            MessageSystemAttributeNames=["MessageGroupId", "MessageDeduplicationId"],
        )["Messages"]
        message = batch[0]
        event = Event.model_validate_json(message["Body"])
        assert (
            event.event_type == kind
            and event.event_id == message["Attributes"]["MessageDeduplicationId"]
        )
        assert event.farmer_id == message["Attributes"]["MessageGroupId"]
        self.last = event
        with worker.heartbeat(self.queue, self.url, message["ReceiptHandle"]):
            result = self.agent.process(event)
        assert self.store.row("SELECT 1 FROM m2_receipts WHERE event=?", event.event_id)
        self.queue.delete_message(
            QueueUrl=self.url, ReceiptHandle=message["ReceiptHandle"]
        )
        if reply:
            assert result
            worker.flush(self.store, self.central)
            assert not self.store.row("SELECT 1 FROM m2_outbox WHERE delivered=0")
            assert (
                self.clients[0].receive_json()
                == self.clients[1].receive_json()
                == result
            )
            self.frames.append(result)
        else:
            assert result is None
        return result


def initial(p):
    p.start()
    frame = p.consume("FROST_DETECTED")
    assert frame.get("plan_version") == 1, frame.get("content")
    assert p.sync("PLAN_UPDATED")["version"] == 1
    plan = p.call(p.path)
    assert (
        plan["resource_version"] == 2 and plan["tasks"][0]["references"][0]["grounding"]
    )
    return plan


def test_initial():
    with Pilot().running(Double()) as p:
        initial(p)


def checkpoint(p):
    p.start(checkpoint=True)
    assert p.consume("FROST_DETECTED")["plan_version"] == 1
    assert p.sync("PLAN_UPDATED")["version"] == 1
    ids = []
    for version, budget in [(2, 3950), (3, 4000)]:
        old = p.call(p.path)
        ids.append(old["tasks"][0]["task_id"])
        assert (
            p.call(
                p.res, "PATCH", dict(resource_version=version + 1, budget_inr=budget)
            )["version"]
            == version + 2
        )
        assert p.consume("RESOURCE_UPDATED")["plan_version"] == version
        assert p.sync("PLAN_UPDATED")["version"] == version
    plan = p.call(p.path)
    assert plan["version"] == 3 and plan["resource_version"] == 5
    assert plan["tasks"][0]["required_resources"]["pump_available"] is True
    assert len(set(ids + [plan["tasks"][0]["task_id"]])) == 1
    return plan


def journey(p, lang="hi"):
    prior = checkpoint(p)
    hypothetical, report = {
        "hi": ("अगर पंप खराब हो जाए तो?", "मेरा पानी का पंप खराब हो गया है"),
        "mr": ("पंप बंद झाला तर?", "पंप बंद आहे"),
        "en": ("what if the pump fails?", "pump failed"),
    }[lang]
    before = p.call(p.res)
    p.submit(hypothetical, lang)
    preview = p.consume("USER_MESSAGE")
    assert (
        preview["references"]
        and preview["references"][0]["grounding"]["rule"] == "tomato_manual"
    )
    assert p.call(p.res) == before and p.call(p.path) == prior
    p.submit(report, lang)
    prompt = p.consume("USER_MESSAGE")
    assert prompt["type"] == "CONFIRMATION_REQUEST" and prompt["change"] == {
        "pump_available": False
    }
    assert prompt["resource_version"] == 5 and p.call(p.res) == before
    p.submit(prompt["confirmation_id"], accepted=True)
    states = []

    def observe_patch(response):
        if response.request.method == "PATCH" and response.status_code == 200:
            states.append(
                p.sql("SELECT count(*) FROM protection_plans WHERE status='ACTIVE'")
            )

    p.http.event_hooks["response"].append(observe_patch)
    reply = p.consume("USER_MESSAGE")
    assert states == [0]
    assert (
        reply["plan_version"] == 4 and reply["language"] == lang and reply["references"]
    )
    assert p.sync("PLAN_UPDATED")["version"] == 4
    assert p.agent.process(p.last) is None
    p.consume("RESOURCE_UPDATED", reply=False)
    stock = p.call(p.res)
    assert stock["version"] == 6 and stock["resources"] == dict(
        before["resources"], pump_available=False
    )
    assert stock["resources"]["water_litres"] == 8000
    plan = p.call(p.path)
    assert plan["version"] == 4 and plan["assessment_id"] == prior["assessment_id"]
    assert plan["resource_version"] == 6 and all(
        not t["required_resources"].get("pump_available") for t in plan["tasks"]
    )
    assert [r["expected_version"] for status, r in p.traffic if status == 200] == [
        0,
        1,
        2,
        3,
    ]
    assert not p.sql(
        "SELECT 1 FROM outbox_events WHERE destination='SQS' AND body->>'event_type'='PLAN_UPDATED'"
    )
    assert p.sql("SELECT count(*) FROM consumption") == 0
    assert (
        p.sql("SELECT count(*) FROM confirmations WHERE consumed_at IS NOT NULL") == 1
    )
    # B's next frame must be its own error, not any of A's broadcasts.
    p.clients[2].send_json({"type": "INVALID"})
    assert p.clients[2].receive_json()["type"] == "ERROR"
    p.sockets.close()
    p.connect()
    assert p.call(p.history)["items"][-1] == reply
    assert p.call("/api/v1/dashboard")["active_plan"]["version"] == 4
    p.call(p.history, account="B", status=404)
    return plan


def test_hindi_checkpoint():
    with Pilot().running(Double()) as p:
        journey(p)


def removal(p):
    p.start()
    revoked = []

    def withdraw(request):
        if request.method == "PUT" and request.url.path == p.path:
            ref = json.loads(request.content)["tasks"][0]["references"][0]["grounding"]
            # Deliberate race: a real committed revocation before the real PUT reaches S1.
            revoke(p.index, ref["passage"])
            revoked.append(ref["passage"])

    p.http.event_hooks["request"].append(withdraw)
    response = p.consume("FROST_DETECTED")
    assert not response.get("plan_id") and len(revoked) == 1
    assert [status for status, _ in p.traffic] == [409]
    assert (
        p.call(p.path) is None and p.sql("SELECT count(*) FROM pilot_publications") == 0
    )
    assert p.sql("SELECT count(*) FROM notifications") == 1
    return revoked[0]


def test_r09_removal():
    with Pilot().running(Double()) as p:
        removal(p)


def complete(p):
    plan = initial(p)
    task = plan["tasks"][0]
    before = p.call(p.res)
    key = str(uuid4())
    url = "/api/v1/tasks/" + task["task_id"]
    payload = {"status": "COMPLETED", "plan_version": 1}
    p.call(url, "PATCH", payload, account="B", status=404)
    changed = p.call(url, "PATCH", payload, key=key)
    assert p.call(url, "PATCH", payload, key=key) == changed
    p.call(url, "PATCH", dict(payload, status="INFEASIBLE"), key=key, status=409)
    p.call(url, "PATCH", payload, status=409)
    assert p.sql("SELECT count(*) FROM consumption") == 1
    stock = p.call(p.res)
    assert stock["version"] == before["version"] + 1
    for field, expected in [
        ("water_litres", 6800),
        ("budget_inr", 3970),
        ("electricity_hours", 3.4),
        ("workers", 3),
    ]:
        assert stock["resources"][field] == expected
    assert p.sql("SELECT count(*) FROM pilot_progress") == 1
    return stock


def test_completion_and_replay():
    with Pilot().running(Double()) as p:
        complete(p)


def replace_failed(p):
    plan = initial(p)
    task = plan["tasks"][0]
    p.call(
        "/api/v1/tasks/" + task["task_id"],
        "PATCH",
        dict(plan_version=1, status="INFEASIBLE"),
    )
    assert p.sync("PLAN_UPDATED")["version"] == 2
    p.submit("replan")
    reply = p.consume("USER_MESSAGE")
    assert reply["plan_version"] == 3, reply["content"]
    assert p.sync("PLAN_UPDATED")["version"] == 3
    old, new = p.call(p.path)["tasks"]
    assert old["status"] == "INFEASIBLE" and old["task_id"] == task["task_id"]
    assert new["task_id"] != old["task_id"] and new["status"] == "PENDING"
    assert p.sql("SELECT count(*) FROM consumption") == 0
    assert p.sql("SELECT count(*) FROM pilot_progress") == 1


def test_failed_and_replacement():
    with Pilot().running(Double()) as p:
        replace_failed(p)


def test_power_and_serial_workers():
    with Pilot().running(Double(), power=False, two_tomatoes=True) as p:
        first = initial(p)
        assert len(first["tasks"]) == 2
        assert len({t["task_id"] for t in first["tasks"]}) == 2
        assert all(
            "pump_available" not in t["required_resources"] for t in first["tasks"]
        )
        p.call(p.res, "PATCH", dict(resource_version=2, workers=1))
        assert p.consume("RESOURCE_UPDATED")["plan_version"] == 2
        assert p.sync("PLAN_UPDATED")["version"] == 2
        assert len(p.call(p.path)["tasks"]) == 2
        ref = first["tasks"][0]["references"][0]["grounding"]
        revoke(p.index, ref["passage"])
        assert p.call("/api/v1/dashboard")["active_plan"] is None
        assert p.call(p.path)["status"] == "SUPERSEDED"


def lifecycle(p):
    from services.central.monitor import tick

    first = initial(p)
    p.now = START + timedelta(minutes=60)
    tick(
        p.engine,
        lambda: p.now,
        "SIMULATION",
        lambda job: simulation.replay(p.now, "HIGH", offset=1),
    )
    assert p.call("/api/v1/dashboard")["active_plan"] is None
    p.sync("RISK_UPDATED")
    assert p.consume("FORECAST_UPDATED")["plan_version"] == 2
    p.sync("PLAN_UPDATED")
    assert first["assessment_id"] != p.call(p.path)["assessment_id"]
    states = []
    for minute, label, severity, kind in [
        (90, "CRITICAL", "CRITICAL", "FROST_ESCALATED"),
        (210, None, "UNKNOWN", "FORECAST_UPDATED"),
        (225, "LOW", "LOW", "FROST_RESOLVED"),
    ]:
        p.now = START + timedelta(minutes=minute)
        row = step(p.engine, minute, label)
        assert row["severity"] == severity and str(row["conversation"]) == p.tid, row
        assert row["status"] == ("CLOSED" if label == "LOW" else "OPEN")
        assert p.call("/api/v1/dashboard")["active_plan"] is None
        p.sync("RISK_UPDATED")
        reply = p.consume(kind)
        if label == "CRITICAL":
            assert reply["plan_version"] == 3
            p.sync("PLAN_UPDATED")
        else:
            assert not reply.get("plan_id")
        states.append([severity, row["status"]])
    assert p.agent.process(p.last) is None
    return states


def closure(p):
    initial(p)
    assert (
        p.sql(
            "SELECT count(*) FROM followups WHERE state='PENDING' AND task_id IS NOT NULL"
        )
        == 1
    )
    p.submit("replan")

    def close_before_write(request):
        if request.method == "PUT":
            p.now = START + timedelta(minutes=60)
            assert step(p.engine, 60, "LOW")["status"] == "CLOSED"

    p.http.event_hooks["request"].append(close_before_write)
    p.consume("USER_MESSAGE", reply=False)
    assert [s for s, _ in p.traffic] == [200, 409]
    p.sync("RISK_UPDATED")
    last = p.consume("FROST_RESOLVED")
    assert p.agent.process(p.last) is None
    assert p.call(p.history)["items"][-1] == last
    assert p.sql("SELECT count(*) FROM followups WHERE state='CANCELLED'") == 1
    assert p.sql("SELECT count(*) FROM protection_plans WHERE status='ACTIVE'") == 0
    return "closed during PUT"


def test_lifecycle():
    with Pilot().running(Double()) as p:
        lifecycle(p)


def test_closure():
    with Pilot().running(Double()) as p:
        closure(p)


def test_race_and_tampering():
    from concurrent.futures import ThreadPoolExecutor
    from copy import deepcopy

    import httpx
    import pytest
    from agent.tools import Conflict

    with Pilot().running(Double()) as p:
        checkpoint(p)
        p.submit("replan")
        winners = []

        def race(request):
            if request.method != "PUT":
                return
            p.http.event_hooks["request"].remove(race)
            proposal = json.loads(request.content)
            assert proposal["expected_version"] == 3
            for field in (
                "plot_id",
                "action",
                "approved",
                "references",
                "required_resources",
            ):
                bad = deepcopy(proposal)
                task = bad["tasks"][0]
                if field == "references":
                    task[field][0]["grounding"]["passage"] = "0" * 64
                elif field == "required_resources":
                    task[field]["workers"] = 0
                else:
                    task[field] = True if field == "approved" else str(uuid4())
                with pytest.raises(httpx.HTTPStatusError) as exc:
                    p.central.tool(p.last, "publish", body=bad, key=str(uuid4()))
                assert exc.value.response.status_code == 422

            def attempt(key):
                try:
                    return p.central.tool(p.last, "publish", body=proposal, key=key)[
                        "version"
                    ]
                except Conflict:
                    return "conflict"

            with ThreadPoolExecutor(2) as pool:
                winners.extend(pool.map(attempt, [str(uuid4()), str(uuid4())]))

        p.http.event_hooks["request"].append(race)
        p.consume("USER_MESSAGE")
        assert set(winners) == {4, "conflict"}
        assert p.sync("PLAN_UPDATED")["version"] == 4
        assert p.sql("SELECT count(*) FROM pilot_publications") == 4


def test_lost_ack():
    import httpx

    with Pilot().running(Double()) as p:

        def lose(response):
            if response.request.method == "PUT" and response.status_code == 200:
                p.http.event_hooks["response"].remove(lose)
                raise httpx.ReadTimeout("Lost response after S1 commit")

        p.http.event_hooks["response"].append(lose)
        initial(p)
        assert len(p.traffic) == 2 and p.traffic[0] == p.traffic[1]
        assert p.sql("SELECT count(*) FROM pilot_publications") == 1
        assert p.agent.process(p.last) is None


def test_rollback():
    import pytest
    from sqlalchemy.exc import DBAPIError

    with Pilot().running(Double()) as p:
        p.start()
        # Fail inside the domain transaction after S1 inserts the audit binding.
        with p.engine.begin() as c:
            query(
                c,
                """CREATE FUNCTION interrupt_plan() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'Injected write failure'; END $$;
                CREATE TRIGGER interrupt BEFORE INSERT ON protection_plans
                FOR EACH ROW EXECUTE FUNCTION interrupt_plan()""",
            )
        with pytest.raises(DBAPIError, match="Injected write failure"):
            p.consume("FROST_DETECTED")
        assert p.call(p.path) is None and not p.sql(
            "SELECT count(*) FROM pilot_publications"
        )
        assert not p.store.row(
            "SELECT 1 FROM m2_receipts WHERE event=?", p.last.event_id
        )
        with p.engine.begin() as c:
            query(c, "DROP TRIGGER interrupt ON protection_plans")
        assert p.agent.process(p.last)["plan_version"] == 1
        assert p.sync("PLAN_UPDATED")["version"] == 1
        assert p.sql("SELECT count(*) FROM pilot_publications") == 1


def test_temporary_preference_and_decline():
    with Pilot().running(Double()) as p:
        first = initial(p)
        before = p.call(p.res)
        p.submit("avoid pump for now", "en")
        assert p.consume("USER_MESSAGE")["plan_version"] == 2
        p.sync("PLAN_UPDATED")
        assert not p.call(p.path)["tasks"][0]["required_resources"].get(
            "pump_available"
        )
        p.submit("reset limits", "en")
        assert p.consume("USER_MESSAGE")["plan_version"] == 3
        p.sync("PLAN_UPDATED")
        assert first["tasks"][0]["task_id"] == p.call(p.path)["tasks"][0]["task_id"]
        p.submit("pump failed", "en")
        prompt = p.consume("USER_MESSAGE")
        p.submit(prompt["confirmation_id"], accepted=False)
        p.consume("USER_MESSAGE")
        assert p.call(p.res) == before and p.call(p.path)["version"] == 3
        assert p.sql("SELECT count(*) FROM pilot_prompts") == 1


def reminder_case(p, obsolete):
    initial(p)
    p.submit("time 70 minutes", "en")
    reply = p.consume("USER_MESSAGE")
    assert reply.get("plan_version") == 2, reply
    p.sync("PLAN_UPDATED")
    p.now = START + timedelta(minutes=40)
    step(p.engine, 40, "HIGH")
    assert p.sql("SELECT count(*) FROM followups WHERE state='DISPATCHED'") == 1
    if obsolete:
        p.call(p.res, "PATCH", dict(resource_version=2, workers=1))
    frame = p.consume("FOLLOWUP_DUE", reply=not obsolete)
    if not obsolete:
        assert frame["plan_version"] == 2
    assert p.agent.process(p.last) is None


def test_due():
    with Pilot().running(Double()) as p:
        reminder_case(p, False)


def test_obsolete():
    with Pilot().running(Double()) as p:
        reminder_case(p, True)


def test_expired_work_hidden():
    with Pilot().running(Double()) as p:
        plan = initial(p)
        p.now = START + timedelta(hours=8)
        assert p.call(p.path)["status"] == "SUPERSEDED"
        assert p.call("/api/v1/dashboard")["active_plan"] is None
        p.call(
            "/api/v1/tasks/" + plan["tasks"][0]["task_id"],
            "PATCH",
            dict(status="COMPLETED", plan_version=1),
            status=409,
        )
        assert not p.sql("SELECT count(*) FROM consumption")
