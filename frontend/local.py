"""Single-user, disposable Phase 4 PWA. No external services."""

import json
import os
import sys
import threading
import traceback
from uuid import UUID
from http.server import ThreadingHTTPServer
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root / "central system")
sys.path[:0] = [str(root), str(root / "agentic-intelligence"), os.getcwd()]
from http.server import BaseHTTPRequestHandler

HERE = root / "frontend"
STATIC = {
    "/": "index.html",
    "/index.html": "index.html",
    "/app.js": "app.js",
    "/style.css": "style.css",
    "/sw.js": "sw.js",
    "/manifest.webmanifest": "manifest.webmanifest",
    "/192.png": "192.png",
    "/512.png": "512.png",
}
ASSETS = {url: HERE / "app" / name for url, name in STATIC.items()}
ASSETS.update(
    {"/farm.bundle.js": HERE / "design/farm.bundle.js", "/farm.webp": HERE / "design/farm.webp"}
)


for name in list(os.environ):
    if name.startswith("AWS_") or name in {
        "SSLKEYLOGFILE",
        "DATABASE_URL",
        "ADVISOR_DATABASE_URL",
        "TEST_DATABASE_URL",
        "ADVISOR_RETRIEVAL",
        "ADVISOR_SIGNING_KEY",
    }:
        del os.environ[name]
os.environ.update(HF_HUB_OFFLINE="1", AWS_EC2_METADATA_DISABLED="true")
from phase4 import Joint, API, Measured
from test_phase2 import Double
from test_phase3 import checkpoint
from understand import FarmRouter
from intelligence.retrieval.local_models import FILES
import hashlib
import hmac


def verified_chat_model():
    folder = root / ".phase2-models"
    for name in ("cpu/llama-completion.exe", "qwen.gguf"):
        path = folder / name
        if not path.is_file():
            return None
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != FILES[name]:
                raise RuntimeError("Local chat model verification failed")
    return folder


LIVE = "--aws-hybrid" in sys.argv
PORT = 4175 if LIVE else 4174 if "--preview" in sys.argv else 4173
HOST = f"127.0.0.1:{PORT}"
# Optional hosting behind an AWS front door (API Gateway / CloudFront), e.g.
# FARMSAATHI_PUBLIC_ORIGIN=https://abc123.execute-api.ap-south-1.amazonaws.com.
# The front door adds X-Origin-Verify: <FARMSAATHI_ORIGIN_SECRET>; that header replaces the
# loopback Host check. FARMSAATHI_BASIC_AUTH=user:password adds a browser password prompt.
# With none of these set, the loopback-only behaviour above is unchanged.
PUBLIC_ORIGIN = os.environ.get("FARMSAATHI_PUBLIC_ORIGIN", "").rstrip("/")
ORIGIN = PUBLIC_ORIGIN or "http://" + HOST
ORIGIN_SECRET = os.environ.get("FARMSAATHI_ORIGIN_SECRET", "")
BIND = os.environ.get("FARMSAATHI_BIND", "127.0.0.1")
BASIC_AUTH = os.environ.get("FARMSAATHI_BASIC_AUTH", "")
if PUBLIC_ORIGIN and not ORIGIN_SECRET:
    raise RuntimeError("FARMSAATHI_ORIGIN_SECRET is required with FARMSAATHI_PUBLIC_ORIGIN")
if BASIC_AUTH:
    import base64

    BASIC_AUTH = "Basic " + base64.b64encode(BASIC_AUTH.encode()).decode()
latest = {"intent": "plan"}
lock = threading.Lock()
pending = None
receipts = {}


def history():
    messages = []
    cursor = 0
    while True:
        batch = p.call(p.history + "?after_seq=" + str(cursor))
        messages.extend(batch["items"])
        if not batch["has_more"]:
            return messages[-80:]
        cursor = batch["next_seq"]


def state():
    return dict(
        dash=p.call(API + "/dashboard"),
        farm=p.call(API + "/farms/" + p.farm),
        resources=p.call(p.res),
        risk=p.call(API + "/farms/" + p.farm + "/risk"),
        plan=p.call(p.path),
        notices=p.call(API + "/notifications")["items"],
        messages=history(),
        pending=pending,
        model=models.model,
        chat_model="Amazon Nova Micro" if LIVE else "Qwen2.5 1.5B" if router.folder else None,
        hybrid=LIVE,
        chat_calls=router.calls,
        latest=latest,
    )


def drain():
    while p.sql(
        "SELECT count(*) FROM outbox_events WHERE destination='SOCKET' AND state='PENDING'"
    ):
        p.sync("PLAN_UPDATED")


def change(body, key):
    global pending
    action = body["action"]
    if action == "ack":
        p.call(API + "/notifications/" + str(UUID(body["id"])) + "/ack", "POST", {}, key=key)
        return
    if action == "task":
        p.call(
            API + "/tasks/" + str(UUID(body["id"])),
            "PATCH",
            dict(plan_version=body["version"], status=body["status"]),
            key=key,
        )
        drain()
        return
    if action == "confirm":
        if (
            not pending
            or body["id"] != pending["confirmation_id"]
            or type(body["accepted"]) is not bool
        ):
            raise ValueError()
        p.submit(body["id"], accepted=body["accepted"])
    elif action == "chat" and not pending and body["lang"] in ("en", "hi", "mr"):
        text = body["text"].strip()
        if not 0 < len(text) <= 2000:
            raise ValueError()
        p.submit(text, body["lang"])
    else:
        raise ValueError()
    reply = p.consume("USER_MESSAGE")
    latest.clear()
    if action == "chat" and router.last == "resources":
        from understand import resource_focus
        latest["focus"] = resource_focus(text)
    latest.update(
        intent=router.last if action == "chat" else "confirmation",
        source=router.source if action == "chat" else "commands",
        accepted=body.get("accepted"),
        message_id=reply["message_id"],
    )
    pending = reply if reply["type"] == "CONFIRMATION_REQUEST" else None
    drain()
    if p.sql("SELECT count(*) FROM outbox_events WHERE destination='SQS' AND state='PENDING'"):
        p.consume("RESOURCE_UPDATED", reply=False)


class App(BaseHTTPRequestHandler):
    def send(self, content, mime, code=200):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def valid(self):
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return False
        if ORIGIN_SECRET:
            return hmac.compare_digest(self.headers.get("X-Origin-Verify", ""), ORIGIN_SECRET)
        return self.headers.get("Host") == HOST

    def authorized(self):
        if not BASIC_AUTH or hmac.compare_digest(
            self.headers.get("Authorization", ""), BASIC_AUTH
        ):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="FarmSaathi", charset="UTF-8"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_GET(self):
        if not self.valid():
            return self.send_error(403)
        if not self.authorized():
            return
        if self.path in ASSETS:
            asset = ASSETS[self.path]
            mime = {
                ".js": "text/javascript",
                ".png": "image/png",
                ".webp": "image/webp",
                ".html": "text/html",
                ".webmanifest": "application/manifest+json",
                ".css": "text/css",
            }
            if not asset.is_file():
                return self.send_error(404)
            return self.send(asset.read_bytes(), mime[asset.suffix])
        if self.path != "/snapshot":
            return self.send_error(404)
        self.respond(False)

    def do_POST(self):
        if (
            not self.valid()
            or self.headers.get("Origin") != ORIGIN
            or self.path != "/action"
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        if not self.authorized():
            return
        self.respond(True)

    def respond(self, update):
        try:
            with lock:
                if update:
                    n = int(self.headers["Content-Length"])
                    if not 0 < n <= 16384:
                        raise ValueError()
                    body = json.loads(self.rfile.read(n))
                    key = str(UUID(body["key"]))
                    if key not in receipts:
                        change(body, key)
                        receipts[key] = body
                    elif receipts[key] != body:
                        raise ValueError()
                raw = json.dumps(state()).encode()
        except Exception:
            traceback.print_exc(limit=3)
            return self.send(b"{}", "application/json", 409 if update else 503)
        self.send(raw, "application/json")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Phase 4 requires assertions enabled")
    models = Measured() if "--models" in sys.argv else Double()
    from contextlib import ExitStack
    from time import monotonic

    with ExitStack() as stack:
        server = stack.enter_context(ThreadingHTTPServer((BIND, PORT), App))
        binding = None
        if LIVE:
            from hybrid import connect

            router, binding = stack.enter_context(connect(
                private_file="--private-env" in sys.argv,
                pilot_id=os.getenv("CROP_PILOT_ID"),
            ))
            router.backup = FarmRouter(verified_chat_model())
        else:
            router = FarmRouter(verified_chat_model())
        p = stack.enter_context(Joint().running(models, queue_binding=binding))
        profile = p.call(API + "/farmers/me")
        p.call(
            API + "/farmers/me",
            "PUT",
            dict(name=profile["name"], preferred_language="en", location=profile["location"]),
        )
        checkpoint(p)
        for consumer in p.consumers:
            consumer.router = router
        state()
        print("http://" + HOST, flush=True)
        try:
            if LIVE:
                server.timeout = 1
                stop = monotonic() + 1800
                while monotonic() < stop:
                    server.handle_request()
                with lock:
                    print("30-minute AWS session ended")
            else:
                server.serve_forever()
        except KeyboardInterrupt:
            pass
