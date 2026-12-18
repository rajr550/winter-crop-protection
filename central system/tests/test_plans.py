import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from services.central import pilot as p
from services.central.api import app_for
from services.central.database import query
from services.central.demo import token, uid
from services.central.simulation import START

BASE = "/api/v1"
PLAN = f"{BASE}/incidents/{uid(106)}/plan"
RES = f"{BASE}/farms/{uid(102)}/resources"
DASH = BASE + "/dashboard"
CALL = "/internal/v1/deliveries"


@pytest.fixture
def client(engine):
    with engine.begin() as c:
        p.setup(c)
    key = secrets.token_bytes(32)
    with TestClient(app_for(engine, key, clock=lambda: START, channels={})) as api:

        def headers(op="A"):
            jwt = token(key, op) if op in ("A", "B") else p.worker(key, op)
            return {"Authorization": "Bearer " + jwt, "Idempotency-Key": str(uuid4())}

        api.h = headers
        yield api


def connect(api, account="A"):
    t = api.post(BASE + "/ws-ticket", headers=api.h(account)).json()["data"]["ticket"]
    return api.websocket_connect(
        "/ws/v1?ticket=" + t, headers={"origin": "http://localhost:5173"}
    )


def test_pump(client, engine):
    a = client.h()
    assert client.get(DASH, headers=a).json()["data"]["active_plan"]["version"] == 3
    with connect(client) as ws, connect(client) as second:
        result = client.post(CALL, headers=client.h("deliver"), json=p.prompt(START))
        assert result.json()["data"]["attempted"] == 2, result.text
        for sock in (ws, second):
            assert sock.receive_json()["change"] == {"pump_available": False}
        patch = p.d.fixture("confirmed")
        headers = client.h("update_resources")
        assert client.patch(RES, headers=headers, json=patch).status_code == 409
        for _ in range(2):
            ws.send_json(p.answer())
            assert ws.receive_json()["seq"] == 2
        assert (
            client.patch(RES, headers=headers, json=dict(patch, workers=0)).status_code
            == 409
        )
        result = client.patch(RES, headers=headers, json=patch)
        assert result.status_code == 200, result.text
        assert client.patch(RES, headers=headers, json=patch).json() == result.json()
        assert (
            client.patch(
                RES, headers=client.h("update_resources"), json=patch
            ).status_code
            == 409
        )
        data = result.json()["data"]
        assert (
            data["version"] == 6
            and data["resources"]["water_litres"] == 8000
            and data["resources"]["pump_available"] is False
        )
        assert client.get(DASH, headers=a).json()["data"]["active_plan"] is None
        plan = p.proposal()
        result = client.put(PLAN, json=plan, headers=client.h("propose_plan"))
        assert result.status_code == 200, result.text
        assert result.json()["data"]["version"] == 4
        for sock in (ws, second):
            frame = sock.receive_json()
            assert frame["type"] == "PLAN_UPDATED" and frame["version"] == 4
        assert client.get(DASH, headers=a).json()["data"]["active_plan"]["version"] == 4
    with engine.connect() as c:
        assert (
            query(
                c,
                "SELECT count(*) FROM outbox_events WHERE body->>'event_type'='RESOURCE_UPDATED'",
            ).scalar()
            == 1
        )


def test_consumption(client, engine):
    path = BASE + "/tasks/" + str(uid(118))
    h = client.h()
    body = dict(plan_version=3, status="COMPLETED")
    first = client.patch(path, headers=h, json=body)
    assert first.status_code == 200, first.text
    assert client.patch(path, headers=h, json=body).json() == first.json()
    assert (
        client.patch(
            path, headers=client.h(), json=dict(body, plan_version=4)
        ).status_code
        == 409
    )
    assert (
        client.get(RES, headers=h).json()["data"]["resources"]["water_litres"] == 7900
    )
    assert (
        client.put(
            PLAN,
            headers=client.h("propose_plan"),
            json=dict(p.proposal(), expected_version=4),
        ).status_code
        == 422
    )
    with engine.connect() as c:
        assert query(c, "SELECT count(*) FROM consumption").scalar() == 1


def test_scopes_and_rejection(client):
    plan = dict(p.proposal(), resource_version=5)
    assert client.put(PLAN, headers=client.h("deliver"), json=plan).status_code == 403
    assert client.get(PLAN, headers=client.h("B")).status_code == 404
    assert client.get(RES, headers=client.h("get_resources")).status_code == 200
    assert client.get(DASH, headers=client.h("get_resources")).status_code == 401
    assert (
        client.patch(
            RES, headers=client.h(), json=dict(resource_version=5, workers=-1)
        ).status_code
        == 422
    )
    assert (
        client.put(
            PLAN, headers=client.h("propose_plan"), json=dict(plan, expected_version=2)
        ).status_code
        == 409
    )
    plan["tasks"][0]["action"] = "Unverified"
    assert (
        client.put(PLAN, headers=client.h("propose_plan"), json=plan).status_code == 422
    )


@pytest.mark.parametrize("mode", ["decline", "expire", "race"])
def test_invalid_confirmation(client, engine, mode):
    with connect(client) as ws:
        result = client.post(CALL, headers=client.h("deliver"), json=p.prompt(START))
        assert result.status_code == 200
        ws.receive_json()
        if mode == "expire":
            with engine.begin() as c:
                query(c, "UPDATE confirmations SET expires_at=:n", n=START)
        ws.send_json(p.answer(mode != "decline"))
        assert ws.receive_json()["type"] == ("ERROR" if mode == "expire" else "ACK")
        if mode == "race":
            assert (
                client.patch(
                    RES, headers=client.h(), json={"resource_version": 5, "workers": 1}
                ).status_code
                == 200
            )
        assert (
            client.patch(
                RES, headers=client.h("update_resources"), json=p.d.fixture("confirmed")
            ).status_code
            == 409
        )
        assert (
            client.get(RES, headers=client.h()).json()["data"]["resources"][
                "pump_available"
            ]
            is True
        )


def test_race_and_close(client, engine):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta

    from services.central.incidents import transition

    data = dict(p.proposal(), resource_version=5)

    def publish(_):
        return client.put(PLAN, headers=client.h("propose_plan"), json=data).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(publish, range(2))) == [200, 409]
    reminders = PLAN.removesuffix("plan") + "followups"
    body = {"due_at": (START + timedelta(minutes=5)).isoformat(), "reason": "NO_REPLY"}
    assert (
        client.post(
            reminders, headers=client.h("schedule_followup"), json=body
        ).status_code
        == 200
    )
    with engine.begin() as c:
        aid = uuid4()
        risk = dict(
            p.d.fixture("risk"), severity="LOW", quality=[], assessment_id=str(aid)
        )
        query(
            c,
            "INSERT INTO risk_assessments SELECT :id,farm_id,forecast_id,rule_version,:r FROM risk_assessments WHERE id=:old",
            id=aid,
            r=risk,
            old=uid(105),
        )
        transition(c, uid(101), uid(102), aid, risk, START)
        assert query(c, "SELECT state FROM followups").scalar() == "CANCELLED"
    data["expected_version"] = 4
    assert publish(None) == 409
    assert client.get(DASH, headers=client.h()).json()["data"]["active_plan"] is None
    assert client.get(PLAN, headers=client.h()).json()["data"]["status"] == "SUPERSEDED"


def test_capacity(client):
    data = dict(p.proposal(), resource_version=5)

    def task(n):
        spec = p.plans.CATALOG[str(uid(n))]
        return dict(
            data["tasks"][0],
            task_id=str(uid(n)),
            action=spec["action"],
            required_resources=spec["resources"],
        )

    data["tasks"].extend([task(119), task(120)])

    def publish():
        return client.put(PLAN, headers=client.h("propose_plan"), json=data).status_code

    data["tasks"][0]["deadline"] = "2026-12-18T19:00:00+05:30"
    assert publish() == 422
    data["tasks"][1]["deadline"] = "2026-12-18T21:30:00+05:30"
    assert publish() == 200


def test_resume_and_ack(client):
    h = client.h()
    with connect(client) as ws:
        for seq in range(1, 53):
            ws.send_json(
                dict(
                    type="USER_MESSAGE",
                    message_id=str(uuid4()),
                    conversation_id=str(uid(107)),
                    incident_id=str(uid(106)),
                    language="hi",
                    content="पंप",
                    attachments=[],
                )
            )
            assert ws.receive_json()["seq"] == seq
    with connect(client):
        path = BASE + "/conversations/" + str(uid(107)) + "/messages"
        first = client.get(path, headers=h).json()["data"]
        second = client.get(path + "?after_seq=50", headers=h).json()["data"]
        assert first["has_more"] and not second["has_more"]
        assert [m["seq"] for m in first["items"] + second["items"]] == list(
            range(1, 53)
        )
    path = BASE + "/notifications"
    notice = client.get(path, headers=h).json()["data"]["items"][0]
    assert notice["acknowledged_at"] is None

    def ack():
        return client.post(
            path + "/" + notice["notification_id"] + "/ack", json={}, headers=client.h()
        ).json()["data"]

    assert ack()["acknowledged_at"] == ack()["acknowledged_at"]
    assert client.get("/health/ready").status_code == 200


def test_phase3_delivery_failure(engine):
    from services.central.delivery import dispatch
    from services.central.demo import seed

    with engine.begin() as c:
        seed(c)

    def unavailable(row):
        raise OSError()

    assert dispatch(engine, "SQS", unavailable)
    assert not dispatch(engine, "SQS", unavailable)
    assert dispatch(engine, "PUSH", lambda _: None)
    with engine.connect() as c:
        assert (
            query(c, "SELECT state FROM outbox_events WHERE destination='SQS'").scalar()
            == "PENDING"
        )


def test_limits_and_health(client):
    assert client.get("/health/live").status_code == 200
    assert (
        client.patch(RES, headers=client.h(), content="x" * 262145).status_code == 413
    )


@pytest.mark.parametrize(
    "stock",
    [
        {"water_litres": 5},
        {"pump_available": False},
        {"electricity_hours": 0},
        {"budget_inr": 25},
        {"workers": 0},
    ],
)
def test_infeasible_after_resource_change(stock, client):
    plan = client.get(PLAN, headers=client.h()).json()["data"]
    plan["expected_version"] = plan.pop("version")
    plan["resource_version"] = 6
    change = client.patch(
        RES, headers=client.h(), json=dict(resource_version=5, **stock)
    )
    assert change.status_code == 200
    assert (
        client.put(PLAN, json=plan, headers=client.h("propose_plan")).status_code == 422
    )
    assert client.get(DASH, headers=client.h()).json()["data"]["active_plan"] is None


def test_noop_and_nonincident(client, engine):
    assert (
        client.patch(
            RES, headers=client.h(), json={"resource_version": 5, "workers": 3}
        ).json()["data"]["version"]
        == 5
    )
    data = {
        "location": p.d.fixture("profile")["location"],
        "total_area_acres": 1,
        "plots": [{"area_acres": 1, "crop": "Tomato"}],
    }
    fid = client.post(BASE + "/farms", headers=client.h("B"), json=data).json()["data"][
        "farm_id"
    ]
    for version in [1, 2, 3]:
        assert (
            client.patch(
                BASE + "/farms/" + fid + "/resources",
                headers=client.h("B"),
                json={"resource_version": version, "workers": version},
            ).status_code
            == 200
        )
    with engine.connect() as c:
        events = (
            query(
                c,
                "SELECT body FROM outbox_events WHERE body->>'event_type'='RESOURCE_UPDATED'",
            )
            .scalars()
            .all()
        )
        assert (
            len(events) == 2
            and events[0]["conversation_id"] == events[1]["conversation_id"]
        )
        assert events[0]["incident_id"] is None


def test_disconnect_before_worker_reply(client):
    prompt = p.prompt(START)
    r = client.post(CALL, headers=client.h("deliver"), json=prompt)
    assert r.json()["data"] == {"attempted": 0, "failed": 0}
    history = client.get(
        BASE + "/conversations/" + str(uid(107)) + "/messages", headers=client.h()
    ).json()["data"]
    assert history["items"][0]["confirmation_id"] == str(uid(113))


def test_status_then_final(client):
    delivery = p.prompt(START)
    prompt = delivery["frame"]
    with connect(client) as ws:
        for extra in [
            dict(type="AGENT_STATUS", stage="CHECKING_WEATHER"),
            dict(type="AGENT_CHUNK", index=0, text="पंप"),
        ]:
            frame = dict(
                extra,
                conversation_id=prompt["conversation_id"],
                message_id=prompt["message_id"],
            )
            result = client.post(
                CALL,
                headers=client.h("deliver"),
                json=dict(delivery, delivery_id=str(uuid4()), frame=frame),
            )
            assert result.json()["data"]["attempted"] == 1
            assert ws.receive_json() == frame
        assert (
            client.post(CALL, headers=client.h("deliver"), json=delivery).json()[
                "data"
            ]["attempted"]
            == 1
        )
        assert ws.receive_json()["seq"] == 1


def test_restart_and_idempotency(engine):
    from services.central.demo import seed

    with engine.begin() as c:
        seed(c)
    key = secrets.token_bytes(32)
    h = {"Authorization": "Bearer " + token(key, "A"), "Idempotency-Key": str(uuid4())}
    for _ in range(2):
        with TestClient(app_for(engine, key, channels={})) as api:
            assert (
                api.patch(
                    RES, headers=h, json={"resource_version": 1, "workers": 2}
                ).json()["data"]["version"]
                == 2
            )
    with engine.connect() as c:
        assert (
            query(
                c,
                "SELECT count(*) FROM outbox_events WHERE body->>'event_type'='RESOURCE_UPDATED'",
            ).scalar()
            == 1
        )
