"""Refresh the supplied synthetic snapshot and exercise one signed API call."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from uuid import uuid4

import httpx
import jwt

from .ingestion.catalogue import SHARED


def example(now):
    body = json.loads((SHARED / "mock_data/combined-request.json").read_text(encoding="utf8"))
    body["weather"]["updated_at"] = now.isoformat()
    body["risk"].update(expected_start=(now+timedelta(hours=3)).isoformat(),
                        expected_end=(now+timedelta(hours=7)).isoformat())
    body["constraints"]["finish_by"] = (now+timedelta(minutes=45)).isoformat()
    return body


def headers(body, route, key, **changes):
    epoch = int(datetime.now(timezone.utc).timestamp())
    claims = dict(iss="crop-agent-v1", sub="crop-agent-v1", aud="advisor", method="POST",
                  path=route, farm_id=body["risk"]["farm_id"], iat=epoch, exp=epoch+60)
    claims.update(changes)
    return {"Authorization": "Bearer " + jwt.encode(claims, key, algorithm="HS256"),
            "Idempotency-Key": str(uuid4())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("route", choices=["guidance", "optimize"])
    parser.add_argument("--simulation", action="store_true", help="Use an isolated in-process service")
    args = parser.parse_args()
    path = "/internal/v1/" + args.route
    body = example(datetime.now(timezone.utc))
    body["mode"] = "guidance" if args.route == "guidance" else "plan"
    if args.simulation:
        import secrets
        from starlette.testclient import TestClient
        from .api import create_app
        key = secrets.token_urlsafe(32)
        client = TestClient(create_app(key, simulation=True))
    else:
        key = os.environ["ADVISOR_SIGNING_KEY"]
        url = httpx.URL(os.environ["ADVISOR_URL"])
        if url.scheme != "https" or not url.host or url.userinfo or url.path != "/" or url.query or url.fragment:
            raise ValueError("Expected an HTTPS origin")
        client = httpx.Client(base_url=url)
    with client:
        response = client.post(path, json=body, headers=headers(body, path, key))
        response.raise_for_status()
        print(json.dumps(response.json(), indent=2, ensure_ascii=False))
