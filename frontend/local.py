"""Loopback-only adapter for the three existing simulation services."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import sys
from urllib.request import build_opener, ProxyHandler, Request
from uuid import UUID

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(ROOT / "agentic-intelligence")]
from agent.demo import Fixture, Service
from intelligence.local_https import simulation_client

HOST = "127.0.0.1:4173"
STATIC = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js",
          "/style.css": "style.css", "/sw.js": "sw.js", "/manifest.webmanifest": "manifest.webmanifest",
          "/192.png": "192.png", "/512.png": "512.png"}
ASSETS = {url: HERE / "app" / name for url, name in STATIC.items()}
ASSETS.update({"/farm.bundle.js": HERE/"design/farm.bundle.js", "/farm.webp": HERE/"design/farm.webp"})

def snapshot():
    token = json.loads((ROOT/"central system/.local/phase3-tokens.json").read_text())["A"]
    http = build_opener(ProxyHandler({}))
    def get(path):
        req = Request("http://127.0.0.1:8002/api/v1/"+path, headers={"Authorization":"Bearer "+token})
        with http.open(req, timeout=4) as response:
            return json.load(response)["data"]
    dash = get("dashboard")
    farm = "farms/"+str(UUID(dash["farm_id"]))
    incident = dash["frost"]
    plan = get("incidents/"+str(UUID(incident["incident_id"]))+"/plan") if incident and dash["active_plan"] else None
    if plan and plan["version"] != dash["active_plan"]["version"]:
        raise ValueError("Plan changed")
    return dict(dash=dash, farm=get(farm), resources=get(farm+"/resources"), risk=get(farm+"/risk"), plan=plan)

def ask(data, lang, query):
    # Separate disposable dialogue, seeded from S1. The fixture uses a relative simulation clock.
    f = Fixture(lang=lang)
    try:
        if f.farm != data["dash"]["farm_id"] or data["dash"]["weather"]["source"] != "SIMULATION":
            raise ValueError("Requires Phase 3 fixture")
        f.data["resources"] = data["resources"]
        f.data["weather"]["current"]["temperature_c"] = data["dash"]["weather"]["temperature_c"]
        with simulation_client() as (client, key):
            f.agent.advisor = Service(str(client.base_url), key, "advisor", client=client)
            f.agent.process(f.event())
            return f.chat(query)["content"]
    finally:
        f.db.db.close()

class Handler(BaseHTTPRequestHandler):
    def send(self, content, mime, code=200):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get("Host") != HOST or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.send_error(403)
        if self.path in ASSETS:
            asset = ASSETS[self.path]
            if not asset.is_file():
                return self.send_error(404)
            mime = {".js":"text/javascript",".webmanifest":"application/manifest+json",".webp":"image/webp"}.get(asset.suffix)
            return self.send(asset.read_bytes(), mime or mimetypes.guess_type(asset.name)[0])
        parts = self.path.split("/")
        if self.path != "/snapshot" and not (len(parts)==4 and parts[1]=="ask" and
                parts[2] in ("en","hi","mr") and parts[3] in ("resources","weather","guidance")):
            return self.send_error(404)
        try:
            result = snapshot()
            if parts[1]=="ask":
                result = {"answer":ask(result, parts[2], parts[3])}
        except Exception as exc:
            print("Local service unavailable", type(exc).__name__, flush=True)
            return self.send(b'{}', "application/json", 503)
        self.send(json.dumps(result).encode(), "application/json")

if __name__ == "__main__":
    print("http://"+HOST, flush=True)
    ThreadingHTTPServer(("127.0.0.1",4173),Handler).serve_forever()
