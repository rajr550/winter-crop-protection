"""Reproducible fault injections. Each test owns a disposable synthetic cluster."""

import json
import time
from uuid import uuid4

import jwt
import pytest
from agent import worker
from agent.tools import Conflict
from starlette.websockets import WebSocketDisconnect

from phase4 import API, MIN, START, Joint, register
from services.central import delivery, domain, monitor, scheduler, simulation, weather
from services.central.database import query
from services.central.demo import token, uid
from test_phase2 import Double
from test_phase3 import initial


@pytest.fixture
def pilot():
    with Joint().running(Double()) as p:
        yield p


def test_f02_f05_shared_area_and_consent(pilot):
    p = pilot
    # The first provider request never completes. Missing data cannot mean LOW.
    (old,) = scheduler.claim(p.engine, START, "SIMULATION")
    monitor.drain(p.engine, START)
    assert p.call(API + "/farms/" + p.farm + "/risk")["severity"] == "UNKNOWN"
    b = register(p, "B", True)
    opt = API + "/farms/" + b + "/monitoring-consent"
    p.call(opt, "POST", {}, account="B")
    when = START + 3 * MIN
    (new,) = scheduler.claim(p.engine, when, "SIMULATION")
    data = weather.normalize(simulation.replay(when, "HIGH"), "SIMULATION", when)
    assert monitor.accept(p.engine, new, data, when)
    assert not monitor.accept(p.engine, old, data, when)
    monitor.drain(p.engine, when, limit=1)
    assert p.sql("SELECT count(*) FROM incidents") == 1
    # A new monitor resumes the remaining cursor after the first farm commits.
    monitor.drain(p.engine, when)
    assert p.sql("SELECT count(*) FROM incidents") == 2
    assert p.sql("SELECT count(*) FROM weather_forecasts") == 1
    assert p.sql("SELECT count(DISTINCT current_forecast) FROM farms") == 1
    assert not p.sql("SELECT count(*) FROM outbox_events WHERE destination='PUSH'")
    assert all(
        a["risk_level"] == "UNKNOWN"
        for a in p.call(API + "/farms/" + b + "/risk", account="B")["plot_assessments"]
    )
    p.now = when
    p.call(
        p.res,
        "PATCH",
        dict(resource_version=1, **domain.fixture("resources")["resources"]),
    )
    p.call(p.res, "PATCH", dict(resource_version=2, budget_inr=3456))
    # Delay A's head. B must progress even with a later A event ready.
    with p.engine.begin() as c:
        query(
            c,
            "UPDATE outbox_events SET available_at=now()-interval '1 second',created_at=now()-interval '2 seconds' WHERE farmer_id=:o AND sequence=1",
            o=uid(101),
        )
    failed = []

    def reject(row):
        failed.append(row)
        raise TimeoutError("publisher outage")

    assert delivery.dispatch(p.engine, "SQS", reject)
    assert failed[0]["farmer_id"] == uid(101)
    assert delivery.dispatch(p.engine, "SQS", p.sender)
    worker.poll(p.queue, p.url, p.consumers[1], wait_seconds=0)
    assert (
        p.sql("SELECT count(*) FROM m2_receipts WHERE farmer=:b", b=str(uid(201))) == 1
    )
    assert not p.sql("SELECT count(*) FROM protection_plans")
    assert not delivery.claim(p.engine, "SQS")
    with p.engine.begin() as c:
        query(
            c,
            "UPDATE outbox_events SET available_at=now() WHERE delivery_id=:d",
            d=failed[0]["delivery_id"],
        )
    retry = delivery.claim(p.engine, "SQS")
    assert (
        retry["attempt"] == 2
        and retry["body"] == failed[0]["body"]
        and retry["event_id"] == failed[0]["event_id"]
    )
    assert delivery.finish(p.engine, retry, "PENDING")
    late = register(p, "B", True)
    p.call(API + "/farms/" + late + "/monitoring-consent", "POST", {}, account="B")
    monitor.drain(p.engine, when)
    assert p.sql("SELECT count(*) FROM incidents") == 3
    assert p.sql("SELECT count(*) FROM weather_forecasts") == 1
    assert not scheduler.claim(p.engine, when, "SIMULATION")
    p.call(p.opt, "DELETE", account="B", status=404)
    key = str(uuid4())
    assert (
        p.call(p.opt, "DELETE", key=key)
        == p.call(p.opt, "DELETE", key=key)
        == dict(farm_id=p.farm, monitoring=False)
    )
    p.now = when + 20 * MIN
    monitor.tick(
        p.engine,
        lambda: p.now,
        "SIMULATION",
        lambda _: simulation.replay(p.now, "CRITICAL"),
    )
    assert (
        p.sql(
            "SELECT count(*) FROM outbox_events WHERE farmer_id=:a AND state='PENDING'",
            a=uid(101),
        )
        == 0
    )
    assert len(p.call(API + "/notifications")["items"]) == 1


def test_f03_f04_redelivery_and_quarantine(pilot, monkeypatch):
    p = pilot
    p.start()
    assert delivery.dispatch(p.engine, "SQS", p.sender)
    handles = []

    def crash(**kw):
        handles.append(kw["ReceiptHandle"])
        raise ConnectionError("lost delete after commit")

    with monkeypatch.context() as patch:
        patch.setattr(p.queue, "delete_message", crash)
        worker.poll(p.queue, p.url, p.consumers[0], wait_seconds=0)
    assert len(handles) == 1
    p.brain.close()
    p.start_brain()
    p.queue.change_message_visibility(
        QueueUrl=p.url, ReceiptHandle=handles[0], VisibilityTimeout=0
    )
    # Moto checks unix_time_millis() > visible_at strictly; advance past the current millisecond.
    time.sleep(0.02)
    worker.poll(p.queue, p.url, p.consumers[1], wait_seconds=0)
    worker.flush(p.store, p.central)
    assert p.clients[0].receive_json() == p.clients[1].receive_json()
    assert p.sync("PLAN_UPDATED")["version"] == 1
    assert (
        p.sql("SELECT count(*) FROM m2_receipts")
        == p.sql("SELECT count(*) FROM m2_outbox")
        == 1
    )
    assert p.sql("SELECT count(*) FROM plan_tasks") == 1 and not p.sql(
        "SELECT count(*) FROM consumption"
    )
    # Poison must reach the real emulator DLQ without changing domain state.
    poison = str(uuid4())
    p.queue.send_message(
        QueueUrl=p.url,
        MessageGroupId=str(uid(101)),
        MessageDeduplicationId=poison,
        MessageBody="{}",
    )
    monkeypatch.setattr(worker, "VISIBILITY", 0)
    for _ in range(4):
        time.sleep(0.02)
        worker.poll(p.queue, p.url, p.consumers[0], wait_seconds=0)
    quarantined = p.queue.receive_message(
        QueueUrl=p.dlq, WaitTimeSeconds=0, VisibilityTimeout=0
    )["Messages"]
    assert len(quarantined) == 1 and quarantined[0]["Body"] == "{}"
    assert p.call(p.path)["version"] == 1 and p.call(p.res)["version"] == 2
    assert p.sql("SELECT count(*) FROM m2_receipts") == 1
    p.submit("help")
    assert p.consume("USER_MESSAGE")["type"] == "AGENT_MESSAGE"


def test_f06_f07_restart_and_history(pilot):
    p = pilot
    initial(p)
    did, owner, body = p.store.row("SELECT id,farmer,body FROM m2_outbox")
    with pytest.raises(Conflict):
        p.central.deliver(did, owner, dict(json.loads(body), content="changed"))
    ticket = p.call(API + "/ws-ticket", "POST")["ticket"]

    def connect(origin="http://localhost:5173"):
        return p.gateway.websocket_connect(
            "/ws/v1?ticket=" + ticket, headers={"origin": origin}
        )

    with pytest.raises(WebSocketDisconnect), connect("https://wrong.invalid"):
        pass
    with connect():
        pass
    with pytest.raises(WebSocketDisconnect), connect():
        pass
    for overrides in [dict(exp=1), dict(iss="wrong")]:
        raw = jwt.encode(
            dict(
                {
                    "iss": "local-simulation",
                    "aud": "s1",
                    "sub": "A",
                    "role": "farmer",
                    "exp": 4000000000,
                },
                **overrides,
            ),
            p.key,
            algorithm="HS256",
        )
        response = p.http.get(p.path, headers={"Authorization": "Bearer " + raw})
        assert response.status_code == 401 and raw not in response.text
    # A token signed for another concrete route cannot read even the same farm.
    from agent.tools import token as signed

    bad = signed(
        p.k1,
        "central",
        dict(
            sub=owner,
            conversation_id=p.tid,
            incident_id=p.iid,
            farm_id=p.farm,
            event_id=p.last.event_id,
            method="GET",
            path=p.path + "/other",
        ),
    )
    assert (
        p.http.get(p.path, headers={"Authorization": "Bearer " + bad}).status_code
        == 403
    )
    p.call(p.history, account="B", status=404)
    # The secondary device is offline. Lose the first ACK after the database commit.
    p.sockets.close()
    p.connect()
    first = p.submit("help")
    p.servers.close()
    p.start_api()
    active = p.call(API + "/ws-ticket", "POST")["ticket"]
    p.clients = [
        p.sockets.enter_context(
            p.gateway.websocket_connect(
                "/ws/v1?ticket=" + active, headers={"origin": "http://localhost:5173"}
            )
        )
    ]
    p.clients[0].send_json(first)
    assert p.clients[0].receive_json()["seq"] == 2
    ids = [first["message_id"]]
    for _ in range(51):
        ids.append(p.submit("help")["message_id"])
    p.sockets.close()
    p.connect()
    first_page = p.call(p.history + "?after_seq=1")
    assert first_page["has_more"] and len(first_page["items"]) == 50
    second = p.call(p.history + "?after_seq=" + str(first_page["next_seq"]))
    items = first_page["items"] + second["items"]
    assert not second["has_more"] and [m["seq"] for m in items] == list(range(2, 54))
    assert [m["message_id"] for m in items] == ids and len(set(ids)) == 52
    assert p.call(API + "/dashboard")["active_plan"]["version"] == 1
    assert (
        p.sql(
            "SELECT count(*) FROM outbox_events WHERE body->>'event_type'='USER_MESSAGE'"
        )
        == 52
    )
    p.clients[2].send_json(first)
    assert p.clients[2].receive_json()["type"] == "ERROR"


def test_f08_concurrent_approval(pilot):
    from concurrent.futures import ThreadPoolExecutor

    p = pilot
    initial(p)
    p.submit("pump failed", "en")
    prompt = p.consume("USER_MESSAGE")

    def accept(ws):
        ws.send_json(
            dict(
                type="CONFIRMATION_RESPONSE",
                confirmation_id=prompt["confirmation_id"],
                message_id=str(uuid4()),
                conversation_id=p.tid,
                incident_id=p.iid,
                accepted=True,
            )
        )
        return ws.receive_json()["type"]

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(accept, p.clients[:2])) == ["ACK", "ERROR"]
    assert p.consume("USER_MESSAGE")["plan_version"] == 2
    p.sync("PLAN_UPDATED")
    p.consume("RESOURCE_UPDATED", reply=False)
    assert p.call(p.res)["version"] == 3
    assert (
        p.sql("SELECT count(*) FROM confirmations WHERE consumed_at IS NOT NULL") == 1
    )
    assert (
        p.sql(
            "SELECT count(*) FROM outbox_events WHERE body->>'event_type'='RESOURCE_UPDATED'"
        )
        == 1
    )
    task = p.call(p.path)["tasks"][0]

    def complete(_):
        response = p.http.patch(
            API + "/tasks/" + task["task_id"],
            headers={
                "Authorization": "Bearer " + token(p.key, "A"),
                "Idempotency-Key": str(uuid4()),
            },
            json={"status": "COMPLETED", "plan_version": 2},
        )
        return response.status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(complete, range(2))) == [200, 409]
    assert p.sql("SELECT count(*) FROM consumption") == 1


def test_f09_evidence_and_unchanged_forecast(pilot):
    p = pilot
    initial(p)
    area = p.sql("SELECT location_id FROM farms")
    # A repeat fetch of exactly the same normalized issue cannot create another warning.
    (job,) = scheduler.claim(p.engine, START + 15 * MIN, "SIMULATION")
    data = p.sql("SELECT data FROM weather_forecasts")
    assert monitor.accept(p.engine, job, data, START + 15 * MIN)
    monitor.drain(p.engine, START + 15 * MIN)
    assert (
        p.sql("SELECT count(*) FROM weather_forecasts")
        == p.sql("SELECT count(*) FROM notifications")
        == 1
    )
    doc = dict(
        issuer="IMD",
        publisher="IMD",
        reference="synthetic-4",
        category="COLD_WAVE",
        status="ACTIVE",
        coverage=["jaipur-demo"],
        issued_at=(START + 16 * MIN).isoformat(),
        valid_until=(START + 90 * MIN).isoformat(),
    )
    with p.engine.begin() as c:
        with pytest.raises(ValueError):
            weather.import_bulletin(c, area, doc, START)
        assert weather.import_bulletin(c, area, doc, START + 16 * MIN)
        assert len(weather.bulletins(c, area, START + 16 * MIN)) == 1
        assert weather.import_bulletin(
            c,
            area,
            dict(doc, status="CANCELLED", issued_at=(START + 17 * MIN).isoformat()),
            START + 17 * MIN,
        )
        assert not weather.bulletins(c, area, START + 17 * MIN)
    monitor.drain(p.engine, START + 17 * MIN)
    assert p.sql("SELECT status FROM incidents") == "OPEN"
    assert p.sql("SELECT count(*) FROM notifications") == 1
    raw = simulation.replay(START + 150 * MIN, "LOW")
    raw["hourly"]["temperature_2m"].pop()
    for minute in (150, 165):
        p.now = START + minute * MIN
        monitor.tick(p.engine, lambda: p.now, "SIMULATION", lambda _: raw)
    assert p.sql("SELECT status FROM incidents") == "OPEN"
    assert p.sql("SELECT count(*) FROM notifications") == 2
    assert p.call(API + "/dashboard")["active_plan"] is None
    assert p.call(API + "/farms/" + p.farm + "/risk")["severity"] == "UNKNOWN"


def test_f10_changed_while_publishing(pilot):
    p = pilot
    p.start()

    def change(request):
        if request.method == "PUT":
            p.http.event_hooks["request"].remove(change)
            p.now = START + 30 * MIN
            monitor.tick(
                p.engine,
                lambda: p.now,
                "SIMULATION",
                lambda _: simulation.replay(p.now, "HIGH", -1),
            )

    p.http.event_hooks["request"].append(change)
    assert not p.consume("FROST_DETECTED").get("plan_id")
    assert p.call(p.path) is None and p.traffic[0][0] == 409
    p.sync("RISK_UPDATED")
    assert p.consume("FORECAST_UPDATED")["plan_version"] == 1
    p.sync("PLAN_UPDATED")
    assert p.call(p.path)["assessment_id"] != p.traffic[0][1]["assessment_id"]


def test_f11_push_failure_and_opt_out(pilot):
    p = pilot
    initial(p)
    assert p.tick(30, "CRITICAL")["severity"] == "CRITICAL"

    def fail(row):
        raise TimeoutError("synthetic provider failure")

    assert delivery.dispatch(p.engine, "PUSH", fail)
    assert (
        p.sql(
            "SELECT count(*) FROM outbox_events WHERE destination='PUSH' AND state='PENDING' AND attempt=1"
        )
        == 1
    )
    assert (
        p.sql("SELECT count(*) FROM notifications WHERE acknowledged_at IS NULL") == 2
    )
    assert p.call(p.opt, "DELETE")["monitoring"] is False
    assert not delivery.dispatch(p.engine, "PUSH", fail)
    assert not delivery.claim(p.engine, "SQS")
    assert not delivery.claim(p.engine, "SOCKET")
    assert p.sql("SELECT count(*) FROM followups WHERE state='PENDING'") == 0
    assert p.sql("SELECT count(*) FROM protection_plans WHERE status='ACTIVE'") == 0
    assert not scheduler.claim(p.engine, START + 60 * MIN, "SIMULATION")
    assert len(p.call(API + "/notifications")["items"]) == 2


def test_f01_denied_model_and_empty_evidence(pilot):
    from intelligence.retrieval.releases import revoke

    p = pilot
    p.start()

    def denied(inputs):
        raise PermissionError("inference disabled")

    p.models.choose = denied
    assert not p.consume("FROST_DETECTED").get("plan_id")
    assert p.call(p.path) is None
    calls = len(p.models.inputs)
    # S2B maps the provider outage to HTTP 503. The worker bounds transport retries at three.
    assert calls == 3 and p.call("/health/ready")["ready"]
    with p.engine.connect() as c:
        hashes = query(c, "SELECT hash FROM rag_eval.passages").scalars().all()
    for h in hashes:
        revoke(p.index, h)
    p.submit("replan")
    response = p.consume("USER_MESSAGE")
    assert not response.get("plan_id") and not response.get("references")
    assert len(p.models.inputs) == calls and p.call(p.path) is None
    assert p.sql("SELECT count(*) FROM notifications") == 1
