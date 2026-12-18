"""Local pump-failure demo with an isolated database and no external deliveries."""

import argparse
import json
import secrets
import socket
import time
from datetime import timedelta
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

import uvicorn
from websockets.sync.client import connect

from . import pilot
from .api import app_for
from .database import local_db, migrate, query
from .demo import export, token, uid
from .gateway import record
from .simulation import START


def run_scenario(port, tokens, clock):
    # Exercise real HTTP and WebSockets without writing the bearer tokens to stdout.
    def request(method, path, role="A", body=None, receipt=None):
        conn = HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            headers = {
                "Authorization": "Bearer " + tokens[role],
                "Content-Type": "application/json",
                "Idempotency-Key": receipt or str(uuid4()),
            }
            conn.request(
                method, path, json.dumps(body) if body is not None else None, headers
            )
            response = conn.getresponse()
            result = json.loads(response.read())
            if response.status >= 400:
                raise RuntimeError(
                    method, path, response.status, result["error"]["code"]
                )
            return result["data"]
        finally:
            conn.close()

    def client():
        ticket = request("POST", "/api/v1/ws-ticket")["ticket"]
        return connect(
            f"ws://127.0.0.1:{port}/ws/v1?ticket={ticket}",
            origin="http://localhost:5173",
            proxy=None,
            open_timeout=5,
        )

    dashboard = "/api/v1/dashboard"
    resources = f"/api/v1/farms/{uid(102)}/resources"
    before = request("GET", dashboard)
    initial = request("GET", resources)
    assert before["active_plan"]["version"] == 3 and initial["version"] == 5
    assert request("GET", dashboard, "B")["farm_id"] is None
    with client() as first, client() as second:
        first.send(
            json.dumps(
                dict(
                    type="USER_MESSAGE",
                    message_id=str(uid(109)),
                    conversation_id=str(uid(107)),
                    incident_id=str(uid(106)),
                    language="hi",
                    content="मेरा पानी का पंप खराब हो गया है।",
                    attachments=[],
                )
            )
        )
        assert json.loads(first.recv(timeout=5))["seq"] == 1
        prompt = pilot.prompt(clock())
        prompt["frame"]["seq"] = 2
        request("POST", "/internal/v1/deliveries", "deliver", prompt)
        for ws in (first, second):
            assert json.loads(ws.recv(timeout=5))["change"] == {"pump_available": False}
        first.send(json.dumps(pilot.answer()))
        assert json.loads(first.recv(timeout=5))["seq"] == 3
        key = str(uuid4())

        def apply():
            return request(
                "PATCH",
                resources,
                "update_resources",
                pilot.d.fixture("confirmed"),
                key,
            )

        changed = apply()
        assert apply() == changed and changed["version"] == 6
        assert (
            changed["resources"]["water_litres"] == 8000
            and changed["resources"]["pump_available"] is False
        )
        assert request("GET", dashboard)["active_plan"] is None
        plan = request(
            "PUT",
            f"/api/v1/incidents/{uid(106)}/plan",
            "propose_plan",
            pilot.proposal(),
        )
        for ws in (first, second):
            frame = json.loads(ws.recv(timeout=6))
            assert frame["type"] == "PLAN_UPDATED" and frame["version"] == 4
    after = request("GET", dashboard)
    assert after["active_plan"]["version"] == plan["version"] == 4
    return dict(
        before=before["active_plan"],
        after=after["active_plan"],
        resources=changed,
        devices_updated=2,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Serve the reconciled checkpoint on port 8002",
    )
    args = parser.parse_args()
    Path(".local").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=".local") as tmp, local_db(tmp) as url:
        engine = migrate(url)
        try:
            with engine.begin() as c:
                pilot.setup(c)
            started = time.monotonic()

            def clock():
                return START + timedelta(seconds=time.monotonic() - started)

            key = secrets.token_bytes(32)
            tokens = {s: token(key, s) for s in ("A", "B")}
            tokens.update(
                {
                    op: pilot.worker(key, op)
                    for op in (
                        "deliver",
                        "update_resources",
                        "propose_plan",
                        "schedule_followup",
                        "get_current_plan",
                        "get_resources",
                        "get_messages",
                    )
                }
            )
            app = app_for(
                engine, key, clock=clock, channels={"SQS": record, "PUSH": record}
            )
            export(app)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 8002 if args.serve else 0))
                server = uvicorn.Server(
                    uvicorn.Config(
                        app, access_log=False, log_level="warning", ws_max_size=65536
                    )
                )
                thread = Thread(target=server.run, kwargs={"sockets": [sock]})
                thread.start()
                try:
                    for _ in range(150):
                        if server.started:
                            break
                        time.sleep(0.05)
                    if not server.started:
                        raise RuntimeError("Gateway startup failed")
                    report = run_scenario(sock.getsockname()[1], tokens, clock)
                    for _ in range(60):
                        with engine.connect() as c:
                            report["queue"] = list(
                                query(
                                    c,
                                    "SELECT body->>'event_type' FROM outbox_events WHERE destination='SQS' AND state='RECORDED' ORDER BY sequence",
                                ).scalars()
                            )
                        if len(report["queue"]) == 4:
                            break
                        time.sleep(0.1)
                    assert report["queue"] == [
                        "FROST_DETECTED",
                        "USER_MESSAGE",
                        "USER_MESSAGE",
                        "RESOURCE_UPDATED",
                    ]
                    Path(".local/phase3-report.json").write_text(
                        json.dumps(report, indent=2)
                    )
                    print(
                        "PASS | pump off | water 8000 L | resources 5 -> 6 | plan 3 -> 4 | two sockets updated",
                        flush=True,
                    )
                    if args.serve:
                        Path(".local/phase3-tokens.json").write_text(json.dumps(tokens))
                        print("http://127.0.0.1:8002/docs | Ctrl+C to stop", flush=True)
                        while thread.is_alive():
                            time.sleep(0.5)
                except KeyboardInterrupt:
                    pass
                finally:
                    server.should_exit = True
                    thread.join()
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
