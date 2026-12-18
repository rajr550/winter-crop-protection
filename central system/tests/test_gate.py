import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from services.central import domain as d
from services.central.api import app_for
from services.central.database import local_db, migrate, query
from services.central.demo import export, record, seed, token, uid


@pytest.fixture(scope="module")
def engine():
    from pathlib import Path
    from tempfile import TemporaryDirectory

    Path(".local/tests").mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=".local/tests") as tmp, local_db(tmp) as url:
        db = migrate(url)
        with db.begin() as c:
            seed(c, False)
        yield db
        db.dispose()


def test_gate(engine):
    key = secrets.token_bytes(32)
    app = app_for(engine, key)
    export(app)

    def headers(s="A", **claims):
        return {
            "Authorization": "Bearer " + token(key, s, **claims),
            "Idempotency-Key": str(uuid4()),
        }

    a, b = headers(), headers("B")
    base = "/api/v1"
    with TestClient(app) as client:

        def get(path, h=a, status=200):
            res = client.get(base + path, headers=h)
            assert res.status_code == status, res.text
            return res.json()["data"]

        assert get("/dashboard")["farm_id"] is None
        assert client.get(base + "/dashboard").status_code == 401
        profile = d.fixture("profile")
        profile.pop("farmer_id")
        profile.pop("farm_ids")
        assert (
            client.put(base + "/farmers/me", headers=a, json=profile).status_code == 200
        )
        farm = d.fixture("farm")
        for p in farm["plots"]:
            p.pop("plot_id")
        body = dict(plots=farm["plots"], total_area_acres=7)

        def create(data):
            return client.post(base + "/farms", headers=a, json=data)

        assert create(dict(body, total_area_acres=1)).status_code == 422
        first = create(body)
        assert first.status_code == 201, first.text
        assert first.json() == create(body).json()
        assert create(dict(body, total_area_acres=8)).status_code == 409
        fid = first.json()["data"]["farm_id"]
        assert len(get("/farms/" + fid)["plots"]) == 2
        assert get("/farms/" + fid + "/resources")["resources"]["workers"] is None
        assert get("/farms/" + fid, b, 404) is None
        with pytest.raises(RuntimeError), engine.begin() as c:
            seed(c)
            raise RuntimeError("forced rollback")
        attempts = []
        record(engine, attempts.append)
        assert not attempts and not get("/notifications")["items"]
        with engine.begin() as c:
            seed(c)
        path = "/dashboard?farm_id=" + str(uid(102))
        assert get(path)["frost"]["risk"] == "HIGH"
        assert len(get("/notifications")["items"]) == 1
        assert get(path, b, 404) is None
        assert not get("/notifications", b)["items"]
        assert get("/farms/" + str(uid(102)) + "/weather")["source"] == "SIMULATION"

        def ticket(h):
            result = client.post(
                base + "/ws-ticket", headers={**h, "Idempotency-Key": str(uuid4())}
            )
            return "/ws/v1?ticket=" + result.json()["data"]["ticket"]

        def connect(url):
            return client.websocket_connect(
                url, headers={"origin": "http://localhost:5173"}
            )

        t = ticket(a)
        tid = str(uid(107))
        turn = dict(
            type="USER_MESSAGE",
            message_id=str(uuid4()),
            conversation_id=tid,
            incident_id=str(uid(106)),
            language="hi",
            content="मेरा पंप खराब है",
            attachments=[],
        )
        with connect(t) as ws:
            ws.send_json(turn)
            assert ws.receive_json()["seq"] == 1
        from starlette.websockets import WebSocketDisconnect

        with pytest.raises(WebSocketDisconnect), connect(t):
            pass
        with connect(ticket(a)) as ws, connect(ticket(b)) as other:
            other.send_json(turn)
            assert other.receive_json()["type"] == "ERROR"
            ws.send_json(turn)
            assert ws.receive_json()["seq"] == 1
            ws.send_json(dict(turn, content="changed"))
            assert ws.receive_json()["code"] == "CONFLICT"
            reply = dict(
                type="AGENT_MESSAGE",
                message_id=str(uuid4()),
                conversation_id=tid,
                seq=2,
                language="hi",
                content="क्या पंप अनुपलब्ध है?",
                suggested_replies=[],
                actions=[],
                references=[],
            )
            callback = dict(
                delivery_id=str(uuid4()), farmer_id=str(uid(101)), frame=reply
            )

            def send(h):
                return client.post("/internal/v1/deliveries", headers=h, json=callback)

            assert send(a).status_code == 401
            worker = headers(
                "worker",
                farmer=str(uid(101)),
                incident=str(uid(106)),
                operation="deliver",
            )
            assert send(worker).json()["data"]["attempted"] == 1
            assert ws.receive_json()["content"] == reply["content"]
            assert send(worker).json()["data"]["attempted"] == 0
        history = "/conversations/" + tid + "/messages"
        assert get(history, b, 404) is None
        assert [x["seq"] for x in get(history)["items"]] == [1, 2]

        def fail_sqs(row):
            attempts.append(row["destination"])
            if row["destination"] == "SQS":
                raise OSError()

        record(engine, fail_sqs)
        assert sorted(attempts) == ["PUSH", "SOCKET", "SQS"]
        events = []
        record(engine, lambda row: events.append(row["body"]))
        assert [x["sequence"] for x in events] == [1, 2]
        assert [x["event_type"] for x in events] == ["FROST_DETECTED", "USER_MESSAGE"]
        with engine.connect() as c:
            assert query(c, "SELECT count(*) FROM websocket_connections").scalar() == 0


def test_registration_race_and_push(engine):
    from concurrent.futures import ThreadPoolExecutor

    key = secrets.token_bytes(32)
    a = {"Authorization": "Bearer " + token(key, "A"), "Idempotency-Key": str(uuid4())}
    b = {"Authorization": "Bearer " + token(key, "B"), "Idempotency-Key": str(uuid4())}
    with TestClient(
        app_for(engine, key), base_url="http://testserver/api/v1/"
    ) as client:
        body = dict(
            total_area_acres=1,
            plots=[dict(area_acres=1, crop="Wheat")],
            location=d.fixture("profile")["location"],
        )
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(lambda _: client.post("farms", headers=b, json=body), range(2))
            )
        assert [r.status_code for r in results] == [201, 201]
        assert results[0].json() == results[1].json()
        sub = client.post(
            "push/subscriptions",
            json=dict(
                d.fixture("subscription"), endpoint="https://example.invalid/test"
            ),
            headers=b,
        )
        path = "push/subscriptions/" + sub.json()["data"]["subscription_id"]
        assert client.delete(path, headers=a).status_code == 404
        assert client.delete(path, headers=b).status_code == 200


def test_bad_inputs(engine):
    key = secrets.token_bytes(32)
    h = {"Authorization": "Bearer " + token(key, "A"), "Idempotency-Key": str(uuid4())}
    with TestClient(app_for(engine, key)) as client:
        assert (
            client.post(
                "/api/v1/farms",
                headers={**h, "Content-Type": "application/json"},
                content="{",
            ).status_code
            == 400
        )
        for ring in (
            [[1, 1], [2, 2], [3, 1]],
            [[1, 1], [2, 2], [1, 2], [2, 1], [1, 1]],
        ):
            data = dict(
                total_area_acres=2,
                plots=[
                    dict(
                        area_acres=1,
                        crop="X",
                        boundary=dict(type="Polygon", coordinates=[ring]),
                    )
                ],
            )
            assert client.post("/api/v1/farms", headers=h, json=data).status_code == 422
        url = (
            "/ws/v1?ticket="
            + client.post("/api/v1/ws-ticket", headers=h).json()["data"]["ticket"]
        )
        from starlette.websockets import WebSocketDisconnect

        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(url, headers={"origin": "http://example.invalid"}),
        ):
            pass
