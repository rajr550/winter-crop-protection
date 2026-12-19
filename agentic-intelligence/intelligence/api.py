"""Read-only ASGI adapter for the Member 2 worker."""

import hashlib
import json
import logging
import os
from collections import OrderedDict
from datetime import datetime, timezone
from threading import Lock
from uuid import UUID, uuid4

import jwt
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from .ingestion.catalogue import load
from .optimization.planner import plan
from .optimization.solver import SearchLimit
from .retrieval.grounding import EvidenceUnavailable, configured_retriever
from .validation.models import Snapshot

ROUTES = {"/internal/v1/guidance": "guidance", "/internal/v1/optimize": "plan"}


def error(status, code):
    return JSONResponse(
        dict(
            success=False,
            data=None,
            error=dict(
                code=code,
                message=code.replace("_", " ").capitalize(),
                request_id=str(uuid4()),
                retryable=status >= 500,
            ),
        ),
        status_code=status,
    )


def authenticate(request, key):
    auth = request.headers.getlist("authorization")
    if len(auth) != 1 or not auth[0].startswith("Bearer "):
        raise ValueError()
    token = auth[0][7:]
    claims = jwt.decode(
        token,
        key,
        algorithms=["HS256"],
        audience="advisor",
        issuer="crop-agent-v1",
        subject="crop-agent-v1",
        options={
            "strict_aud": True,
            "require": ["iss", "aud", "sub", "iat", "exp", "method", "path", "farm_id"],
        },
    )
    if (
        any(type(claims[k]) is not int for k in ("iat", "exp"))
        or claims["exp"] - claims["iat"] != 60
        or claims["method"] != request.method
        or claims["path"] != request.url.path
        or request.scope.get("raw_path", request.url.path.encode()) != request.url.path.encode()
        or request.url.query
    ):
        raise ValueError()
    return claims["farm_id"]


def create_app(key=None, *, simulation=False, clock=None, evaluation=None):
    if evaluation is not None and not simulation:
        raise ValueError("Evaluation is isolated to simulation")
    if clock and not simulation:
        raise ValueError("Only simulations may override the advisor clock")
    key = key or os.environ.get("ADVISOR_SIGNING_KEY", "")
    if len(key.encode()) < 32:
        raise RuntimeError("Set ADVISOR_SIGNING_KEY to a dedicated random key of at least 32 bytes")
    rules = load(simulation)
    retriever = None if simulation else configured_retriever(os.environ)
    # Only store request fingerprints, never farm records. Recheck the clock on retry.
    seen = OrderedDict()
    lock = Lock()

    async def respond(request):
        try:
            farm = authenticate(request, key)
        except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
            return error(401, "INVALID_SERVICE_TOKEN")
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return error(400, "EXPECTED_JSON")
        buf = bytearray()
        async for chunk in request.stream():
            if len(buf) + len(chunk) > 1048576:
                return error(413, "BODY_TOO_LARGE")
            buf.extend(chunk)
        try:
            operation = UUID(request.headers.get("idempotency-key", ""))
            raw = json.loads(buf)
            digest = hashlib.sha256(
                json.dumps(raw, sort_keys=True, allow_nan=False).encode()
            ).digest()
        except (ValueError, RecursionError):
            return error(400, "INVALID_JSON_OR_OPERATION_ID")
        try:
            lookup = request.url.path == "/internal/v1/evidence"
            if lookup and (not isinstance(raw, dict) or not isinstance(raw.get("citation"), dict)):
                return error(422, "INVALID_CITATION")
            s = Snapshot.model_validate(raw.get("snapshot") if lookup else raw)
        except ValidationError:
            return error(422, "INVALID_SNAPSHOT")
        if (
            farm != s.resources.farm_id
            or farm != s.risk.farm_id
            or (s.weather and farm != s.weather.farm_id)
        ):
            return error(403, "FARM_MISMATCH")
        if not lookup and ROUTES[request.url.path] != s.mode:
            return error(422, "MODE_MISMATCH")
        scope = (farm, request.url.path, operation)
        with lock:
            if seen.get(scope, digest) != digest:
                return error(409, "OPERATION_CHANGED")
            seen[scope] = digest
            if len(seen) > 4096:
                seen.popitem(last=False)
        try:
            instant = clock() if clock else datetime.now(timezone.utc)
            if evaluation is not None:
                if farm not in evaluation.farms:
                    return error(403, "EVALUATION_SCOPE")
                if lookup:
                    try:
                        data = await run_in_threadpool(
                            evaluation.explain, raw["citation"], s, instant, raw.get("task")
                        )
                    except (KeyError, TypeError, ValueError, AttributeError):
                        return error(422, "INVALID_CITATION")
                else:
                    data = await run_in_threadpool(evaluation.decide, s, instant, operation)
            elif not simulation and retriever is None:
                # No approved catalogue can fall through to an ungrounded plan.
                if rules:
                    raise EvidenceUnavailable()
                data = None
            else:
                data = await run_in_threadpool(
                    plan, s, rules, instant, simulation, retriever=retriever
                )
        except EvidenceUnavailable:
            logging.getLogger("uvicorn.error").warning("advisor_evidence_unavailable")
            return error(503, "EVIDENCE_UNAVAILABLE")
        except SearchLimit:
            return error(503, "PLANNER_CAPACITY_EXCEEDED")
        return JSONResponse(dict(success=True, data=data, error=None))

    async def fallback(request, exc):
        return error(getattr(exc, "status_code", 500), "REQUEST_FAILED")

    async def ready(request):
        if evaluation is not None:
            try:
                await run_in_threadpool(evaluation.ready)
            except Exception:
                return error(503, "EVIDENCE_UNAVAILABLE")
        elif not simulation and (not rules or retriever is None):
            return error(503, "EVIDENCE_UNAVAILABLE")
        return JSONResponse({"status": "ready", "simulation": simulation})

    async def health(request):
        return JSONResponse({"status": "ok"})

    routes = [Route(path, respond, methods=["POST"]) for path in ROUTES]
    if evaluation is not None:
        routes.append(Route("/internal/v1/evidence", respond, methods=["POST"]))
    routes.append(Route("/healthz", health, methods=["GET"]))
    routes.append(Route("/readyz", ready, methods=["GET"]))
    app = Starlette(routes=routes, exception_handlers={404: fallback, 405: fallback, 500: fallback})
    app.router.redirect_slashes = False
    return app
