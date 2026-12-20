"""Single-user PWA bridge. No public listener, Lambda URL or credentials in JavaScript."""

import argparse
import base64
import hashlib
import json
import mimetypes
import re
import secrets
import time
import webbrowser
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from botocore.config import Config

from agent.free_plan import require_free_plan
from team_check import ALIAS, FUNCTION, PROFILE, REGION, check

PACKAGE = Path(__file__).resolve().parent / ".localdeps/farm-api.zip"
ASSETS = {
    "index.html",
    "app.js",
    "style.css",
    "farm.bundle.js",
    "farm.webp",
    "manifest.webmanifest",
    "192.png",
    "512.png",
    "sources.json",
}


class Bridge:
    def __init__(self, client, account):
        self.client = client
        self.function = f"arn:aws:lambda:{REGION}:{account}:function:{FUNCTION}:{ALIAS}"
        self.remaining = 60
        self.cookie = None

    def call(self, method, path, body):
        if (method, path) not in {("GET", "/snapshot"), ("POST", "/action")}:
            return 404, b"{}"
        if self.remaining <= 0:
            return 429, b"{}"
        self.remaining -= 1
        event = dict(
            rawPath=path,
            requestContext=dict(domainName="private.invalid", http=dict(method=method)),
            headers={"origin": "https://private.invalid", "content-type": "application/json"},
            cookies=[self.cookie] if self.cookie else [],
            body=body,
        )
        response = self.client.invoke(
            FunctionName=self.function,
            InvocationType="RequestResponse",
            Payload=json.dumps(event).encode(),
        )
        if response.get("FunctionError") or response.get("StatusCode") != 200:
            return 502, b"{}"
        result = json.load(response["Payload"])
        if result.get("cookies"):
            cookie = result["cookies"][0].split(";", 1)[0]
            if not re.fullmatch("__Host-farm=[a-f0-9]{64}", cookie):
                return 502, b"{}"
            self.cookie = cookie
        status = result["statusCode"]
        if status not in (200, 400, 401, 403, 404, 409, 413):
            return 502, b"{}"
        return status, json.dumps(json.loads(result["body"]), allow_nan=False).encode()


class Local(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, raw=b"", kind="application/json", **extra):
        self.send_response(status)
        for name, value in extra.items():
            self.send_header(name, value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        app = self.server
        if self.headers.get("Host") != app.host:
            return self.reply(403)
        if self.command == "GET" and app.once and self.path == "/start/" + app.once:
            app.once = None
            return self.reply(
                303,
                Location="/",
                **{
                    "Set-Cookie": f"pilot={app.token}; Path=/; SameSite=Strict; HttpOnly; Max-Age=900"
                },
            )
        jar = SimpleCookie()
        jar.load(self.headers.get("Cookie", ""))
        if "pilot" not in jar or jar["pilot"].value != app.token:
            return self.reply(403)
        body = ""
        if self.command == "POST":
            if (
                self.headers.get("Origin") != "http://" + app.host
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")
            ):
                return self.reply(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    return self.reply(413)
                body = self.rfile.read(size).decode()
                if not isinstance(json.loads(body), dict):
                    return self.reply(400)
            except ValueError:
                return self.reply(400)
        else:
            asset = "index.html" if self.path == "/" else self.path[1:]
            if asset in ASSETS:
                kind = mimetypes.guess_type(asset)[0] or "application/octet-stream"
                if asset.endswith(".js"):
                    kind = "text/javascript"
                return self.reply(200, app.bundle.read("frontend/web/" + asset), kind)
            if asset == "sw.js":
                return self.reply(
                    200, b"// No persistent cache on the private bridge", "text/javascript"
                )
        try:
            result = app.bridge.call(self.command, self.path, body)
        except Exception:
            return self.reply(502, b"{}")
        self.reply(*result)

    do_POST = do_GET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-private-invoke", action="store_true")
    if not parser.parse_args().allow_private_invoke:
        parser.error(
            "Disabled. Verify team access, Free plan and private Lambda configuration first."
        )
    import boto3

    from agent.aws_runtime import verify_identity

    expected, remote_hash = check(require_function=True)
    if base64.b64encode(hashlib.sha256(PACKAGE.read_bytes()).digest()).decode() != remote_hash:
        raise SystemExit("Deployed code differs from the local package. Review before connecting.")
    with zipfile.ZipFile(PACKAGE) as bundle, HTTPServer(("127.0.0.1", 0), Local) as server:
        for asset in ASSETS:
            bundle.getinfo("frontend/web/" + asset)
        session = boto3.Session(profile_name=PROFILE, region_name=REGION)
        creds = session.get_credentials()
        if not creds or creds.method != "login":
            raise SystemExit("Use temporary farm-team browser login.")
        verify_identity(session, expected)
        require_free_plan(session, expected)
        client = session.client(
            "lambda",
            region_name=REGION,
            config=Config(
                ignore_configured_endpoint_urls=True,
                retries={"total_max_attempts": 1},
                connect_timeout=3,
                read_timeout=12,
            ),
        )
        server.bridge = Bridge(client, expected)
        server.bundle = bundle
        server.host = "127.0.0.1:" + str(server.server_port)
        server.token = secrets.token_hex(32)
        server.once = secrets.token_urlsafe(32)
        server.timeout = 1
        stop = time.monotonic() + 900
        if not webbrowser.open("http://" + server.host + "/start/" + server.once):
            raise SystemExit("Could not launch the local browser.")
        while time.monotonic() < stop and server.bridge.remaining:
            server.handle_request()


if __name__ == "__main__":
    main()
