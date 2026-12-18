"""Local-only pilot runner and test doubles. No network transports leave the laptop."""

import json
import secrets
import time
from pathlib import Path
from threading import Thread
from uuid import UUID

import jwt
import uvicorn

from . import domain as d
from .api import app_for
from .database import local_db, migrate, query
from .models import Callback, Event, Turn


def uid(n):
    return UUID(f"00000000-0000-4000-8000-{n:012}")


def token(key, subject, **claims):
    worker = subject == "worker"
    return jwt.encode(
        dict(
            iss="local-simulation",
            aud="s1-worker" if worker else "s1",
            sub=subject,
            role="worker" if worker else "farmer",
            exp=int(time.time()) + 3600,
            **claims,
        ),
        key,
        algorithm="HS256",
    )


def seed(c, warning=True):
    for n, s in [(101, "A"), (201, "B")]:
        query(
            c,
            "INSERT INTO farmers(id,issuer,subject) VALUES(:o,'local-simulation',:s) ON CONFLICT DO NOTHING",
            o=uid(n),
            s=s,
        )
    if not warning:
        return
    if query(c, "SELECT id FROM farms WHERE id=:f", f=uid(102)).first():
        return
    profile = d.fixture("profile")
    for field in ["farmer_id", "farm_ids"]:
        profile.pop(field)
    query(c, "UPDATE farmers SET profile=:p WHERE id=:o", p=profile, o=uid(101))
    data = d.fixture("farm")
    data["location"] = None
    d.register(c, uid(101), data, profile, seed=data)
    query(
        c,
        "INSERT INTO push_subscriptions(farmer_id,endpoint,keys) VALUES(:o,:endpoint,:keys)",
        o=uid(101),
        **d.fixture("subscription"),
    )
    d.open_high(
        c,
        uid(101),
        uid(102),
        d.fixture("risk"),
        d.fixture("weather"),
        uid(106),
        uid(107),
    )


def record(engine, sink):
    # Phase 1 single-dispatcher recorder. A failed FIFO head blocks only its owner.
    with engine.connect() as c:
        rows = (
            query(
                c,
                "SELECT * FROM outbox_events WHERE state='PENDING' ORDER BY sequence NULLS LAST",
            )
            .mappings()
            .all()
        )
    blocked = set()
    for r in rows:
        fifo = r["destination"] == "SQS"
        if fifo and r["farmer_id"] in blocked:
            continue
        state = "RECORDED"
        try:
            sink(r)
        except OSError:
            state = "PENDING"
            if fifo:
                blocked.add(r["farmer_id"])
        with engine.begin() as c:
            query(
                c,
                "UPDATE outbox_events SET attempt=attempt+1,state=:s WHERE delivery_id=:d",
                s=state,
                d=r["delivery_id"],
            )


def export(app):
    from .mutations import Decision, Prompt, Proposal

    for name, doc in [
        ("confirmation-response", Decision.model_json_schema()),
        ("confirmation-request", Prompt.model_json_schema()),
        ("plan-put", Proposal.model_json_schema()),
        ("openapi", app.openapi()),
        ("queue", Event.model_json_schema()),
        ("callback", Callback.model_json_schema()),
        ("turn", Turn.model_json_schema()),
    ]:
        Path("contracts", name + ".json").write_text(
            json.dumps(doc, indent=2), encoding="utf8"
        )


def run(smoke=False):
    with local_db(".local/demo") as url:
        engine = migrate(url)
        try:
            with engine.begin() as c:
                seed(c)
            key = secrets.token_bytes(32)
            from .gateway import record as sink

            app = app_for(engine, key, channels={"SQS": sink, "PUSH": sink})
            export(app)
            tokens = {s: token(key, s) for s in ("A", "B")}
            tokens["worker"] = token(
                key,
                "worker",
                farmer=str(uid(101)),
                incident=str(uid(106)),
                operation="deliver",
            )
            Path(".local/tokens.json").write_text(json.dumps(tokens))
            if smoke:
                verify_loopback(app, tokens)
            else:
                uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)
        finally:
            engine.dispose()


def verify_loopback(app, tokens):
    """Start the real ASGI server on an ephemeral loopback port and shut down cleanly."""
    import socket
    from http.client import HTTPConnection

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="warning")
        )
        thread = Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)

            conn = HTTPConnection("127.0.0.1", sock.getsockname()[1], timeout=5)
            try:
                conn.request(
                    "GET",
                    f"/api/v1/dashboard?farm_id={uid(102)}",
                    headers={"Authorization": "Bearer " + tokens["A"]},
                )
                res = conn.getresponse()
                assert (
                    res.status == 200
                    and json.loads(res.read())["data"]["frost"]["risk"] == "HIGH"
                )
                print("Loopback dashboard OK")
            finally:
                conn.close()
        finally:
            server.should_exit = True
            thread.join()


if __name__ == "__main__":
    import sys

    run("--smoke" in sys.argv)
