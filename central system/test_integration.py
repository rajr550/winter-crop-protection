"""Windows laptop acceptance run. Uses disposable PostgreSQL and emulated FIFO."""

import json
import secrets
import ssl
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from threading import Event
from uuid import uuid4

import boto3
import pytest
from agent import worker
from agent.commands import Commands
from agent.contracts import Event as FIFO
from agent.engine import Agent
from agent.store import Store
from agent.tools import Service, token
from intelligence.local_https import certificate, simulation_client
from intelligence.local_tls import handshake, verified_client
from moto import mock_aws

from services.central import delivery, demo, integration
from services.central import domain as d
from services.central.api import app_for
from services.central.database import local_db, migrate, query
from services.central.demo import uid


@contextmanager
def database():
    with TemporaryDirectory(dir=".") as folder, local_db(folder) as url:
        engine = migrate(url)
        try:
            yield engine, url.replace("postgresql+psycopg", "postgresql")
        finally:
            engine.dispose()


def test_tls():
    with TemporaryDirectory(dir=".") as a, TemporaryDirectory(dir=".") as b:
        pem, private, trust = certificate(a)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(pem, private)
        handshake(server, trust, "localhost")
        for ca, host in [(certificate(b)[2], "localhost"), (trust, "other.invalid")]:
            with pytest.raises(ssl.SSLCertVerificationError):
                handshake(server, ca, host)


def second(c):
    def copy(name):
        return json.loads(
            json.dumps(d.fixture(name)).replace("8000-0000000001", "8000-0000000002")
        )

    profile = copy("profile")
    profile.pop("farmer_id")
    profile.pop("farm_ids")
    query(c, "UPDATE farmers SET profile=:p WHERE id=:o", p=profile, o=uid(201))
    farm = dict(copy("farm"), location=None)
    d.register(c, uid(201), farm, profile, seed=farm)
    d.open_high(
        c, uid(201), uid(202), copy("risk"), copy("weather"), uid(206), uid(207)
    )


def turn():
    return dict(
        type="USER_MESSAGE",
        message_id=str(uuid4()),
        conversation_id=str(uid(107)),
        incident_id=str(uid(106)),
        language="hi",
        content="\u092e\u094c\u0938\u092e",
        attachments=[],
    )


def test_upgrade():
    with database() as (engine, _):
        with engine.begin() as c:
            demo.seed(c)
            frame = turn()
            d.save_turn(c, uid(101), frame, uid(106))
        integration.install(engine)
        integration.install(engine)
        with engine.begin() as c:
            query(c, "CREATE SCHEMA evidence")
            query(c, "CREATE EXTENSION vector WITH SCHEMA evidence")
            version = query(
                c, "SELECT extversion FROM pg_extension WHERE extname='vector'"
            ).scalar_one()
            distance = query(
                c,
                """SELECT '[1,0]'::evidence.vector
                OPERATOR(evidence.<->) '[0,1]'::evidence.vector""",
            ).scalar_one()
            print(
                "pgvector", version, "PostgreSQL TLS", query(c, "SHOW ssl").scalar_one()
            )
            assert 1.41 < distance < 1.42
        with engine.begin() as c:
            assert d.save_turn(c, uid(101), frame, uid(106)) == (1, False)
            assert d.save_turn(c, uid(101), turn(), uid(106)) == (2, True)


@mock_aws
def test_gate():
    with database() as (engine, dsn), ExitStack() as stack:
        integration.install(engine)
        with pytest.raises(RuntimeError), engine.begin() as c:
            demo.seed(c)
            raise RuntimeError("rollback incident")
        with engine.begin() as c:
            for table in [
                "incidents",
                "m2_threads",
                "outbox_events",
                "risk_assessments",
            ]:
                assert not query(c, "SELECT 1 FROM " + table).first()
            demo.seed(c)
        with engine.begin() as c:
            second(c)
        with pytest.raises(RuntimeError), engine.begin() as c:
            d.save_turn(c, uid(101), turn(), uid(106))
            raise RuntimeError("rollback turn")
        with engine.connect() as c:
            assert not query(c, "SELECT 1 FROM m2_messages").first()
            assert (
                query(
                    c, "SELECT count(*) FROM outbox_events WHERE destination='SQS'"
                ).scalar()
                == 2
            )

        password = secrets.token_hex(24)
        integration.grant_worker(engine, password)
        dsn = "postgresql://pilot_worker:" + password + "@" + dsn.split("@")[1]
        instant = datetime(2026, 12, 18, 18, 29, tzinfo=timezone.utc)

        def clock():
            return instant

        farmer, key = secrets.token_bytes(32), secrets.token_hex(32)
        client, gateway = stack.enter_context(
            verified_client(app_for(engine, farmer, worker_key=key, clock=clock))
        )
        advisor, secret = stack.enter_context(simulation_client(clock=clock))
        central = Service(str(client.base_url), key, client=client)
        intelligence = Service(str(advisor.base_url), secret, "advisor", advisor)
        queue = boto3.client("sqs", region_name="us-east-1")
        url = queue.create_queue(
            QueueName="crop.fifo", Attributes={"FifoQueue": "true"}
        )["QueueUrl"]
        send = delivery.sqs_sender(queue, url)

        def headers(account):
            return {
                "Authorization": "Bearer " + demo.token(farmer, account),
                "Idempotency-Key": str(uuid4()),
            }

        sockets = stack.enter_context(ExitStack())

        def connect(account):
            t = client.post("/api/v1/ws-ticket", headers=headers(account)).json()[
                "data"
            ]["ticket"]
            return sockets.enter_context(
                gateway.websocket_connect(
                    "/ws/v1?ticket=" + t, headers={"origin": "http://localhost:5173"}
                )
            )

        a, other, b = connect("A"), connect("A"), connect("B")
        path = "/api/v1/conversations/" + str(uid(107)) + "/messages"
        assert client.get(path, headers=headers("B")).status_code == 404
        assert client.get("/api/v1/farmers/me").status_code == 401
        assert client.get("/health/ready").json()["data"]["ready"]
        agents = []
        for _ in range(2):
            store = Store(dsn, initialized=True)
            stack.callback(store.db.close)
            agents.append(Agent(store, central, Commands(), intelligence, clock=clock))

        assert store.row(
            "SELECT has_table_privilege(current_user,'m2_messages','INSERT')"
        ) == (False,)
        assert store.row(
            "SELECT has_table_privilege(current_user,'farmers','SELECT')"
        ) == (False,)
        with engine.connect() as c:
            event = FIFO.model_validate(
                query(
                    c,
                    "SELECT body FROM outbox_events WHERE destination='SQS' AND farmer_id=:o",
                    o=uid(101),
                ).scalar_one()
            )
        assert central.tool(event, "profile")["farmer_id"] == event.farmer_id
        assert central.tool(event, "farm")["plots"][0]["plot_id"] == str(uid(103))
        assert central.tool(event, "plan") is None
        weather = central.tool(event, "weather")
        assert weather["source"] == "SIMULATION" and isinstance(
            weather["current"]["temperature_c"], (int, float)
        )
        risk = central.tool(event, "risk")
        assert (
            risk["assessment_id"] == event.assessment_id and risk["severity"] == "HIGH"
        )
        assert (
            central.tool(event, "incident")["conversation_id"] == event.conversation_id
        )
        resources = central.tool(event, "resources")
        assert (
            resources["farm_id"] == event.farm_id
            and resources["resources"]["workers"] is None
        )
        resource_path = "/api/v1/farms/" + event.farm_id + "/resources"
        scope = dict(
            sub=event.farmer_id,
            method="GET",
            path=resource_path,
            farm_id=event.farm_id,
            incident_id=event.incident_id,
            conversation_id=event.conversation_id,
            event_id=event.event_id,
        )
        for invalid in [
            dict(sub=str(uid(201))),
            dict(farm_id=str(uid(202))),
            dict(method="PATCH"),
            dict(event_id=str(uuid4())),
            dict(path="/api/v1/farmers/me"),
        ]:
            jwt = token(key, "central", {**scope, **invalid})
            assert (
                client.get(
                    resource_path, headers={"Authorization": "Bearer " + jwt}
                ).status_code
                == 403
            )
        assert (
            client.patch(
                resource_path,
                headers=headers("A"),
                json=dict(resource_version=99, workers=1),
            ).status_code
            == 409
        )

        for audience, signing_key in [("advisor", key), ("central", secret)]:
            invalid_token = token(signing_key, audience, scope)
            assert (
                client.get(
                    resource_path, headers={"Authorization": "Bearer " + invalid_token}
                ).status_code
                == 401
            )

        paused, resume = Event(), Event()
        process = agents[0].process

        def pause(event):
            assert event.farmer_id == str(uid(101))
            paused.set()
            assert resume.wait(15)
            return process(event)

        agents[0].process = pause
        with ThreadPoolExecutor(1) as pool:
            assert delivery.dispatch(engine, "SQS", send)
            first = pool.submit(worker.poll, queue, url, agents[0], wait_seconds=0)
            try:
                assert paused.wait(4)
                assert delivery.dispatch(engine, "SQS", send)
                worker.poll(queue, url, agents[1], wait_seconds=0)
                assert store.row("SELECT farmer FROM m2_receipts") == (str(uid(201)),)
            finally:
                resume.set()
            first.result()
        assert store.row("SELECT count(*) FROM m2_receipts") == (2,)
        worker.flush(store, central)
        assert store.row("SELECT count(*) FROM m2_outbox WHERE delivered=1") == (2,)
        msg = a.receive_json()
        assert msg == other.receive_json() and msg["seq"] == 1
        assert b.receive_json()["conversation_id"] == str(uid(207))
        for detail in [
            dict(type="AGENT_STATUS", stage="CHECKING_WEATHER"),
            dict(type="AGENT_CHUNK", index=0, text="..."),
        ]:
            progress = dict(
                detail, message_id=str(uuid4()), conversation_id=event.conversation_id
            )
            assert (
                central.deliver(str(uuid4()), event.farmer_id, progress)["attempted"]
                == 2
            )
            assert a.receive_json() == other.receive_json() == progress
        assert store.row(
            "SELECT last_seq FROM m2_threads WHERE conversation=?",
            event.conversation_id,
        ) == (1,)
        instant += timedelta(minutes=2)  # Cross midnight IST.
        frame = turn()
        # A foreign thread cannot be submitted under B's authenticated ticket.
        b.send_json(frame)
        assert b.receive_json()["type"] == "ERROR"
        for peer in (a, other):
            peer.send_json(frame)
            assert peer.receive_json()["seq"] == 2
        a.send_json(dict(frame, content="different"))
        assert a.receive_json()["code"] == "CONFLICT"
        b.send_json(
            dict(frame, incident_id=str(uid(206)), conversation_id=str(uid(207)))
        )
        assert b.receive_json()["code"] == "CONFLICT"
        assert delivery.dispatch(engine, "SQS", send)
        worker.poll(queue, url, agents[1], wait_seconds=0)
        assert store.row("SELECT count(*) FROM m2_receipts") == (3,)
        worker.flush(store, central)
        assert store.row("SELECT count(*) FROM m2_outbox WHERE delivered=1") == (3,)
        reply = a.receive_json()
        assert reply == other.receive_json() and reply["language"] == "hi"
        did, owner, raw = store.row(
            "SELECT id,farmer,body FROM m2_outbox ORDER BY created DESC LIMIT 1"
        )
        assert central.deliver(did, owner, json.loads(raw))["attempted"] == 0
        sockets.close()
        history = client.get(path, headers=headers("A")).json()["data"]["items"]
        assert [x["seq"] for x in history] == [1, 2, 3]
        assert history[-1] == reply

        # A closure has exactly one durable terminal reply. Old submissions cannot reopen it.
        from services.central.incidents import transition

        def reassess(c, owner, farm, severity):
            previous = d.incident(c, owner, "i.farm_id=:f", f=farm)
            aid = uuid4()
            risk = dict(
                previous["risk"],
                severity=severity,
                quality=[],
                source_references=[],
                assessment_id=str(aid),
                stale=False,
            )
            wid = query(
                c,
                "SELECT forecast_id FROM risk_assessments WHERE id=:a",
                a=previous["assessment_id"],
            ).scalar_one()
            query(
                c,
                "INSERT INTO risk_assessments VALUES(:a,:f,:w,'simulation-v1',:r)",
                a=aid,
                f=farm,
                w=wid,
                r=risk,
            )
            transition(c, owner, farm, aid, risk, instant)
            query(
                c,
                "UPDATE farms SET current_assessment=:a,current_forecast=:w WHERE id=:f",
                a=aid,
                w=wid,
                f=farm,
            )

        with engine.begin() as c:
            reassess(c, uid(101), uid(102), "LOW")
        assert delivery.dispatch(engine, "SQS", send)
        worker.poll(queue, url, agents[1], wait_seconds=0)
        assert store.row("SELECT count(*) FROM m2_receipts") == (4,)
        with engine.connect() as c:
            closed = FIFO.model_validate(
                query(
                    c,
                    """SELECT body FROM outbox_events WHERE
                destination='SQS' AND body->>'event_type'='FROST_RESOLVED'""",
                ).scalar_one()
            )
        assert agents[1].process(closed) is None
        assert central.tool(closed, "incident")["status"] == "CLOSED"
        assert store.row(
            "SELECT count(*) FROM m2_messages WHERE conversation=?",
            event.conversation_id,
        ) == (4,)
        # Replaying a signed callback with altered content must fail.
        from agent.tools import Conflict

        with pytest.raises(Conflict):
            central.deliver(did, owner, dict(reply, content="changed"))
        worker.flush(store, central)
        assert store.row("SELECT count(*) FROM m2_outbox WHERE delivered=1") == (4,)
        a = connect("A")
        missed = client.get(path + "?after_seq=3", headers=headers("A")).json()["data"][
            "items"
        ]
        assert [m["seq"] for m in missed] == [4]
        a.send_json(turn())
        assert a.receive_json()["code"] == "CONFLICT"
        assert store.row(
            "SELECT last_seq FROM m2_threads WHERE conversation=?",
            event.conversation_id,
        ) == (4,)

        # Initial setup is quiet. The next update has a real, read-only farm scope.
        for version in [1, 2]:
            result = client.patch(
                resource_path,
                headers=headers("A"),
                json=dict(resource_version=version, workers=version),
            )
            assert result.json()["data"]["version"] == version + 1
        with engine.connect() as c:
            changed = FIFO.model_validate(
                query(
                    c,
                    """SELECT body FROM outbox_events
                WHERE destination='SQS' AND body->>'event_type'='RESOURCE_UPDATED'""",
                ).scalar_one()
            )
        assert (
            changed.incident_id is None
            and changed.conversation_id != event.conversation_id
        )
        assert delivery.dispatch(engine, "SQS", send)
        worker.poll(queue, url, agents[1], wait_seconds=0)
        assert store.row("SELECT count(*) FROM m2_receipts") == (5,)
        # Validate all seven names at the S1-to-S2 boundary, including later lifecycle events.
        from services.central.incidents import reminders

        with engine.begin() as c:
            for severity in ["CRITICAL", "HIGH"]:
                reassess(c, uid(201), uid(202), severity)
            query(
                c,
                "UPDATE farms SET review_at=:n WHERE id=:f",
                n=instant + timedelta(days=1),
                f=uid(202),
            )
            query(
                c,
                """INSERT INTO followups(incident_id,due_at,reason,expected_seq)
                        VALUES(:id,:n,'TASK_REMINDER',2)""",
                id=uid(206),
                n=instant,
            )
        reminders(engine, instant)
        with engine.connect() as c:
            events = [
                FIFO.model_validate(r)
                for r in query(
                    c, "SELECT body FROM outbox_events WHERE destination='SQS'"
                ).scalars()
            ]
        assert {e.event_type for e in events} == {
            "FROST_DETECTED",
            "FROST_ESCALATED",
            "FORECAST_UPDATED",
            "FROST_RESOLVED",
            "USER_MESSAGE",
            "RESOURCE_UPDATED",
            "FOLLOWUP_DUE",
        }
        assert len(events) == len({e.event_id for e in events})


def test_service_contracts():
    """Independent route exercise with S1's accepted simulation catalogue."""
    from intelligence.smoke import example

    from services.central import pilot
    from services.central.simulation import START

    farmer, key = secrets.token_bytes(32), secrets.token_hex(32)
    with database() as (engine, dsn), ExitStack() as stack:
        integration.install(engine)
        with engine.begin() as c:
            pilot.setup(c)
            event = FIFO.model_validate(
                query(
                    c, "SELECT body FROM outbox_events WHERE destination='SQS'"
                ).scalar_one()
            )
        api, _ = stack.enter_context(
            verified_client(
                app_for(engine, farmer, worker_key=key, clock=lambda: START)
            )
        )
        central = Service(str(api.base_url), key, client=api)

        def call(method, path, body=None):
            headers = {
                "Authorization": "Bearer " + demo.token(farmer, "A"),
                "Idempotency-Key": str(uuid4()),
            }
            result = api.request(method, "/api/v1/" + path, headers=headers, json=body)
            assert result.is_success, (path, result.status_code)
            envelope = result.json()
            assert envelope["success"] and envelope["error"] is None
            return envelope["data"]

        notification = call("GET", "notifications")["items"][0]
        nid = notification["notification_id"]
        assert call("POST", "notifications/" + nid + "/ack", {})["acknowledged_at"]
        sid = call("POST", "push/subscriptions", d.fixture("subscription"))[
            "subscription_id"
        ]
        assert call("DELETE", "push/subscriptions/" + sid)["subscription_id"] == sid
        plan = central.tool(event, "plan")
        assert plan["version"] == 3
        plan.pop("version")
        plan.update(expected_version=3)
        plan["tasks"][0]["reason"] = "Simulation update"
        write = str(uuid4())
        for _ in range(2):
            published = central.tool(event, "publish", body=plan, key=write)
            assert published["version"] == 4
        task = plan["tasks"][0]["task_id"]
        assert (
            call("PATCH", "tasks/" + task, {"plan_version": 4, "status": "COMPLETED"})[
                "version"
            ]
            == 5
        )
        follow = central.tool(
            event,
            "schedule",
            key=str(uuid4()),
            body=dict(
                reason="TASK_REMINDER",
                due_at=(START + timedelta(minutes=5)).isoformat(),
            ),
        )
        assert follow["followup_id"]
        advisor, secret = stack.enter_context(simulation_client(clock=lambda: START))
        service = Service(str(advisor.base_url), secret, "advisor", advisor)
        snapshot = example(START)
        synthetic = event.model_copy(update={"farm_id": snapshot["risk"]["farm_id"]})
        for mode in ("guidance", "plan"):
            data = service.advise(synthetic, dict(snapshot, mode=mode))
            assert len(data["tasks"]) == 2 and all(t["action"] for t in data["tasks"])

        # Use an actual worker transaction for the prompt and a structured S1 decision.
        password = secrets.token_hex(24)
        integration.grant_worker(engine, password)
        store = Store(
            "postgresql://pilot_worker:" + password + "@" + dsn.split("@")[1],
            initialized=True,
        )
        stack.callback(store.db.close)
        prompt = pilot.prompt(START)["frame"]
        store.commit(event, "prompt", prompt, "hi", clock=lambda: START)
        worker.flush(store, central)
        assert store.row("SELECT delivered FROM m2_outbox") == (1,)
        from agent.tools import Conflict

        with pytest.raises(Conflict):
            central.tool(event, "patch", body=d.fixture("confirmed"), key=str(uuid4()))
        with engine.begin() as c:
            for fresh in [True, False]:
                assert d.save_turn(
                    c, uid(101), pilot.answer(), uid(106), now=START
                ) == (2, fresh)
        operation = str(uuid4())
        for _ in range(2):
            updated = central.tool(
                event, "patch", body=d.fixture("confirmed"), key=operation
            )
            assert (
                updated["version"] == 6
                and updated["resources"]["pump_available"] is False
            )
