"""Single-process local gateway. Only the runner holds the demo signing key."""

import asyncio
import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from pydantic import TypeAdapter, ValidationError
from starlette.exceptions import HTTPException as HTTPError

from . import domain as d
from . import plans, publication
from . import resources as res
from .database import one, query
from .models import Callback, Empty, Farm, Profile, Subscription, Turn
from .mutations import Decision, Patch, Progress, Proposal, Reminder


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def response(data, status=200):
    return JSONResponse(
        dict(success=True, data=jsonable_encoder(data), error=None), status
    )


def app_for(
    engine,
    key,
    origin="http://localhost:5173",
    *,
    clock=lambda: datetime.now(UTC),
    channels=None,
    worker_key=None,
):
    from .integration import verify

    if worker_key is not None and (
        len(worker_key.encode()) < 32
        or worker_key.encode() == (key if isinstance(key, bytes) else key.encode())
        or not engine.get_execution_options().get("shared_threads")
    ):
        raise ValueError("Install shared threads and use a dedicated worker key")
    incoming = TypeAdapter(Turn | Decision)
    from .gateway import Gateway

    gateway = Gateway(engine, clock, channels)
    app = FastAPI(lifespan=gateway.lifespan, title="S1 simulation", version="1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin],
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )
    router = APIRouter(prefix="/api/v1")
    app.state.gateway = (
        gateway  # Local pilot drives the real socket outbox in deterministic steps.
    )
    live = gateway.live
    from collections import deque

    requests = deque()

    @app.middleware("http")
    async def limits(request, call_next):
        # One loopback pilot instance. Hosted limits should be per principal.
        if request.url.path.startswith("/health/"):
            return await call_next(request)
        now = time.monotonic()
        while requests and requests[0] < now - 60:
            requests.popleft()
        if len(requests) >= 600:
            reply = await error(request, HTTPException(429, "Too many requests"))
            reply.headers["Retry-After"] = "60"
            return reply
        requests.append(now)
        if request.method in ("POST", "PATCH", "PUT"):
            size = 0
            chunks = []
            async for chunk in request.stream():
                size += len(chunk)
                if size > 262144:
                    return await error(request, HTTPException(413, "Request too large"))
                chunks.append(chunk)
            request._body = b"".join(chunks)
        return await call_next(request)

    @app.get("/health/live")
    def alive():
        return response({"alive": True})

    @app.get("/health/ready")
    def ready():
        from sqlalchemy.exc import SQLAlchemyError

        try:
            with engine.connect() as c:
                if (
                    query(c, "SELECT version_num FROM alembic_version").scalar()
                    != "006"
                ):
                    raise HTTPException(503)
                if (
                    worker_key
                    and query(c, "SELECT version FROM shared_revision").scalar_one()
                    != "phase1-001"
                ):
                    raise HTTPException(503)
                return response(dict(ready=True))
        except SQLAlchemyError as exc:
            raise HTTPException(503) from exc

    instance = uuid4()

    @app.exception_handler(HTTPError)
    async def error(request, e):
        return JSONResponse(
            dict(
                success=False,
                data=None,
                error=dict(
                    code={
                        409: "VERSION_CONFLICT",
                        404: "NOT_FOUND",
                        401: "UNAUTHORIZED",
                        403: "FORBIDDEN",
                    }.get(e.status_code, "INVALID_REQUEST"),
                    message=str(e.detail),
                    request_id=str(uuid4()),
                    retryable=e.status_code in (429, 503),
                ),
            ),
            e.status_code,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, e):
        return await error(
            request,
            HTTPException(
                400 if any(x["type"] == "json_invalid" for x in e.errors()) else 422,
                "Invalid request",
            ),
        )

    bearer = HTTPBearer(auto_error=False)

    def credentials(value=Depends(bearer)):
        return "Bearer " + value.credentials if value else ""

    def auth(authorization: str = Depends(credentials)):
        try:
            if not authorization.startswith("Bearer "):
                raise jwt.InvalidTokenError()
            claims = jwt.decode(
                authorization[7:],
                key,
                algorithms=["HS256"],
                issuer="local-simulation",
                audience="s1",
                options={"require": ["sub", "exp", "role"]},
            )
            if claims["role"] != "farmer":
                raise HTTPException(403)
            with engine.connect() as c:
                return dict(
                    d.require(
                        one(
                            c,
                            "SELECT * FROM farmers WHERE issuer=:iss AND subject=:sub",
                            **claims,
                        )
                    ),
                    exp=claims["exp"],
                )
        except jwt.InvalidTokenError as exc:
            raise HTTPException(401) from exc

    def scoped(operation, allow_farmer=False):
        def resolve(request: Request, authorization: str = Depends(credentials)):
            if allow_farmer:
                try:
                    return auth(authorization)
                except HTTPException as exc:
                    if exc.status_code != 401:
                        raise
            if worker_key is not None:
                return verify(engine, worker_key, authorization, request, operation)
            try:
                claims = jwt.decode(
                    authorization.removeprefix("Bearer "),
                    key,
                    algorithms=["HS256"],
                    issuer="local-simulation",
                    audience="s1-worker",
                    options={
                        "require": ["sub", "exp", "farmer", "incident", "operation"]
                    },
                )
                owner = UUID(claims["farmer"])
                iid = UUID(claims["incident"])
            except (
                jwt.InvalidTokenError,
                ValueError,
                TypeError,
                AttributeError,
            ) as exc:
                raise HTTPException(401) from exc
            if claims["sub"] != "worker" or claims["operation"] != operation:
                raise HTTPException(403)
            with engine.connect() as c:
                row = d.require(d.incident(c, owner, "i.id=:i", i=iid))
                for field in ("incident_id", "farm_id", "conversation_id"):
                    if (
                        field in request.path_params
                        and str(row[field]) != request.path_params[field]
                    ):
                        raise HTTPException(403)
                return dict(
                    id=owner,
                    worker=True,
                    incident=iid,
                    operation=operation,
                    farm=row["farm_id"],
                )

        return resolve

    scope_get_farmer_profile = scoped("get_farmer_profile", True)
    scope_get_farm_details = scoped("get_farm_details", True)
    scope_get_resources = scoped("get_resources", True)
    scope_get_risk_assessment = scoped("get_risk_assessment", True)
    scope_get_weather_forecast = scoped("get_weather_forecast", True)
    scope_get_incident = scoped("get_incident", True)
    scope_get_current_plan = scoped("get_current_plan", True)
    scope_update_resources = scoped("update_resources", True)
    scope_propose_plan = scoped("propose_plan")
    scope_schedule_followup = scoped("schedule_followup")
    scope_get_messages = scoped("get_messages", True)

    def write(request, user, key, body, operation, status=200):
        params = dict(o=user["id"], m=request.method, p=request.url.path, k=key)
        params["caller"] = (
            str(user["id"])
            if not user.get("worker")
            else f"worker/{user['id']}/{user['incident']}/{user['operation']}"
        )
        fingerprint = digest(json.dumps(body, sort_keys=True))
        with engine.begin() as c:
            # Lock before looking up the receipt. A concurrent retry sees the commit.
            current = one(
                c, "SELECT profile FROM farmers WHERE id=:o FOR UPDATE", **params
            )
            previous = one(
                c,
                "SELECT digest,result FROM receipts WHERE caller=:caller AND method=:m AND path=:p AND key=:k",
                **params,
            )
            if previous:
                if previous["digest"] != fingerprint:
                    d.conflict()
                result = previous["result"]
            else:
                result = jsonable_encoder(operation(c, current["profile"]))
                query(
                    c,
                    "INSERT INTO receipts VALUES(:caller,:m,:p,:k,:h,:r)",
                    **params,
                    h=fingerprint,
                    r=result,
                )
        return response(result, status)

    def ids(c, o):
        return list(
            query(
                c, "SELECT id FROM farms WHERE farmer_id=:o ORDER BY id", o=o
            ).scalars()
        )

    @router.get("/farmers/me")
    def profile(u=Depends(scope_get_farmer_profile)):
        if u.get("worker"):
            with engine.connect() as c:
                u["profile"] = query(
                    c, "SELECT profile FROM farmers WHERE id=:o", o=u["id"]
                ).scalar_one()
        with engine.connect() as c:
            return response(
                dict(
                    u["profile"],
                    farmer_id=u["id"],
                    farm_ids=[u["farm"]] if u.get("worker") else ids(c, u["id"]),
                )
                if u["profile"]
                else None
            )

    @router.put("/farmers/me")
    def put_profile(
        request: Request,
        body: Profile,
        idempotency_key: UUID = Header(),
        u=Depends(auth),
    ):
        data = body.model_dump(mode="json")

        def update(c, _):
            query(c, "UPDATE farmers SET profile=:p WHERE id=:o", p=data, o=u["id"])
            return dict(data, farmer_id=u["id"], farm_ids=ids(c, u["id"]))

        return write(request, u, idempotency_key, data, update)

    @router.post("/farms", status_code=201)
    def create(
        request: Request, body: Farm, idempotency_key: UUID = Header(), u=Depends(auth)
    ):
        data = body.model_dump(mode="json")
        return write(
            request,
            u,
            idempotency_key,
            data,
            lambda c, p: d.register(c, u["id"], data, p),
            201,
        )

    if engine.get_execution_options().get("grounded_pilot"):

        @router.post("/farms/{farm_id}/monitoring-consent")
        def consent(
            request: Request,
            farm_id: UUID,
            body: Empty,
            idempotency_key: UUID = Header(),
            u=Depends(auth),
        ):
            # This explicit pilot opt-in is confined to the synthetic Jaipur feed.
            def enable(c, _):
                now = clock()
                farm = d.require(
                    one(
                        c,
                        """UPDATE farms f SET monitoring=true, review_at=:now
                    FROM weather_locations w WHERE f.location_id=w.id AND w.provider='SIMULATION'
                    AND w.area_key='jaipur-demo' AND f.id=:f AND f.farmer_id=:o
                    RETURNING f.id farm_id,f.location_id,f.monitoring""",
                        now=now,
                        f=farm_id,
                        o=u["id"],
                    )
                )
                query(
                    c,
                    "UPDATE weather_locations SET next_check_at=:now WHERE id=:a AND (forecast_id IS NULL OR next_check_at<=:now)",
                    now=now,
                    a=farm["location_id"],
                )
                return dict(farm_id=farm_id, monitoring=True)

            return write(request, u, idempotency_key, {}, enable)

        @router.delete("/farms/{farm_id}/monitoring-consent")
        def withdraw(
            request: Request,
            farm_id: UUID,
            idempotency_key: UUID = Header(),
            u=Depends(auth),
        ):
            # Close the monitoring session without announcing an agricultural all-clear.
            def disable(c, _):
                d.require(
                    one(
                        c,
                        """UPDATE farms SET monitoring=false,review_at=NULL,
                    current_assessment=NULL,current_forecast=NULL
                    WHERE id=:f AND farmer_id=:o RETURNING id""",
                        f=farm_id,
                        o=u["id"],
                    )
                )
                query(
                    c,
                    """UPDATE incidents SET status='CLOSED',reason='CONSENT_WITHDRAWN',
                    closed_at=:n WHERE farm_id=:f AND status='OPEN'""",
                    f=farm_id,
                    n=clock(),
                )
                query(
                    c,
                    """UPDATE protection_plans SET status='SUPERSEDED' WHERE status='ACTIVE'
                    AND incident_id IN (SELECT id FROM incidents WHERE farm_id=:f)""",
                    f=farm_id,
                )
                query(
                    c,
                    """UPDATE followups SET state='CANCELLED' WHERE state='PENDING'
                    AND incident_id IN (SELECT id FROM incidents WHERE farm_id=:f)""",
                    f=farm_id,
                )
                # Fence unsent rows. Already transmitted data cannot be recalled.
                query(
                    c,
                    """UPDATE outbox_events SET state='SKIPPED',lease_token=NULL,
                    lease_until=NULL,finished_at=now() WHERE state='PENDING' AND farmer_id=:o
                    AND body->>'incident_id' IN (SELECT id::text FROM incidents WHERE farm_id=:f)""",
                    o=u["id"],
                    f=farm_id,
                )
                return dict(farm_id=farm_id, monitoring=False)

            return write(request, u, idempotency_key, {}, disable)

    @router.get("/farms")
    def farms(u=Depends(auth)):
        with engine.connect() as c:
            return response(
                dict(items=[d.farm(c, u["id"], f) for f in ids(c, u["id"])])
            )

    @router.get("/farms/{farm_id}")
    def farm(farm_id: UUID, u=Depends(scope_get_farm_details)):
        with engine.connect() as c:
            return response(d.farm(c, u["id"], farm_id))

    @router.get("/farms/{farm_id}/resources")
    def resources(farm_id: UUID, u=Depends(scope_get_resources)):
        with engine.connect() as c:
            return response(
                d.require(
                    one(
                        c,
                        "SELECT r.* FROM farm_resources r JOIN farms f ON r.farm_id=f.id WHERE f.id=:f AND farmer_id=:o",
                        f=farm_id,
                        o=u["id"],
                    )
                )
            )

    def snapshot(c, o, f):
        d.require(one(c, "SELECT id FROM farms WHERE farmer_id=:o AND id=:f", o=o, f=f))
        current = one(
            c,
            """SELECT r.data risk,w.data weather,i.id incident_id,i.revision,t.id conversation_id,r.id assessment_id
        FROM farms f JOIN risk_assessments r ON r.id=f.current_assessment
        LEFT JOIN weather_forecasts w ON w.id=f.current_forecast
        LEFT JOIN incidents i ON i.farm_id=f.id AND i.status='OPEN' AND i.hazard='FROST'
        LEFT JOIN conversations t ON t.incident_id=i.id WHERE f.id=:f AND f.farmer_id=:o""",
            f=f,
            o=o,
        )
        if current:
            current = dict(current)
            if current["weather"]:
                current["weather"] = dict(
                    current["weather"], farm_id=str(f), stale=current["risk"]["stale"]
                )
            return current
        return d.incident(c, o, "i.farm_id=:f AND i.status='OPEN'", f=f)

    if worker_key:
        snapshot_scope = scoped("get_advisor_snapshot")

        @app.get("/internal/v1/incidents/{incident_id}/advisor-snapshot")
        def advisor_snapshot(incident_id: UUID, u=Depends(snapshot_scope)):
            # Bind the entire planning read to one MVCC snapshot. Balances already
            # reflect completed consumption, which must never be subtracted twice.
            with engine.connect().execution_options(
                isolation_level="REPEATABLE READ"
            ) as c:
                row = d.require(d.incident(c, u["id"], "i.id=:i", i=incident_id))
                current = snapshot(c, u["id"], u["farm"])
                if row["status"] != "OPEN" or current["incident_id"] != incident_id:
                    d.conflict()
                farm_data = d.farm(c, u["id"], u["farm"])
                profile = query(
                    c, "SELECT profile FROM farmers WHERE id=:o", o=u["id"]
                ).scalar_one()
                location = farm_data.get("location") or profile["location"]
                return response(
                    dict(
                        incident_id=incident_id,
                        revision=row["revision"],
                        assessment_id=row["assessment_id"],
                        farm_id=u["farm"],
                        plots=farm_data["plots"],
                        location={k: location.get(k) for k in ("state", "district")},
                        weather=current["weather"],
                        risk=current["risk"],
                        publication=publication.binding(
                            c, row, plans.latest(c, incident_id), clock()
                        )
                        if publication.enabled(c)
                        else None,
                        plan=plans.latest(c, incident_id, clock()),
                        resources=one(
                            c,
                            "SELECT * FROM farm_resources WHERE farm_id=:f",
                            f=u["farm"],
                        ),
                        consumption=[
                            dict(r)
                            for r in query(
                                c,
                                "SELECT task_id,amounts FROM consumption WHERE incident_id=:i ORDER BY task_id",
                                i=incident_id,
                            ).mappings()
                        ],
                    )
                )

    @router.get("/dashboard")
    def dashboard(farm_id: UUID | None = None, u=Depends(auth)):
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as c:
            o = u["id"]
            f = farm_id or next(iter(ids(c, o)), None)
            row = snapshot(c, o, f) if f else None
            weather = row["weather"] if row else None
            return response(
                dict(
                    farmer_id=o,
                    farm_id=f,
                    preferred_language=(u["profile"] or {}).get("preferred_language"),
                    weather=dict(
                        weather["current"],
                        stale=weather["stale"],
                        updated_at=weather["updated_at"],
                        source=weather["source"],
                    )
                    if weather
                    else None,
                    frost=d.summary(row) if row else None,
                    active_plan=plans.active(c, row, clock()),
                )
            )

    @router.get("/farms/{farm_id}/risk")
    def risk(farm_id: UUID, u=Depends(scope_get_risk_assessment)):
        with engine.connect() as c:
            return response((snapshot(c, u["id"], farm_id) or {}).get("risk"))

    @router.get("/farms/{farm_id}/weather")
    def weather(farm_id: UUID, u=Depends(scope_get_weather_forecast)):
        with engine.connect() as c:
            return response((snapshot(c, u["id"], farm_id) or {}).get("weather"))

    @router.get("/incidents/{incident_id}")
    def incident(incident_id: UUID, u=Depends(scope_get_incident)):
        with engine.connect() as c:
            row = d.require(d.incident(c, u["id"], "i.id=:i", i=incident_id))
            return response(
                {k: v for k, v in row.items() if k not in ("weather", "risk")}
            )

    @router.get("/incidents/{incident_id}/plan")
    def plan(incident_id: UUID, u=Depends(scope_get_current_plan)):
        incident(incident_id, u)
        with engine.connect() as c:
            return response(plans.latest(c, incident_id, clock()))

    @router.patch("/farms/{farm_id}/resources")
    def patch(
        request: Request,
        farm_id: UUID,
        body: Patch,
        idempotency_key: UUID = Header(),
        u=Depends(scope_update_resources),
    ):
        return write(
            request,
            u,
            idempotency_key,
            body.model_dump(mode="json", exclude_unset=True),
            lambda c, _: res.edit(c, u, farm_id, body, clock()),
        )

    @router.put("/incidents/{incident_id}/plan")
    def publish(
        request: Request,
        incident_id: UUID,
        body: Proposal,
        idempotency_key: UUID = Header(),
        u=Depends(scope_propose_plan),
    ):
        return write(
            request,
            u,
            idempotency_key,
            body.model_dump(mode="json"),
            lambda c, _: plans.publish(
                c, u["id"], incident_id, body, clock(), event=u.get("event_id")
            ),
        )

    @router.patch("/tasks/{task_id}")
    def progress(
        request: Request,
        task_id: UUID,
        body: Progress,
        idempotency_key: UUID = Header(),
        u=Depends(auth),
    ):
        return write(
            request,
            u,
            idempotency_key,
            body.model_dump(mode="json"),
            lambda c, _: plans.progress(c, u["id"], task_id, body, clock()),
        )

    @router.post("/incidents/{incident_id}/followups")
    def follow(
        request: Request,
        incident_id: UUID,
        body: Reminder,
        idempotency_key: UUID = Header(),
        u=Depends(scope_schedule_followup),
    ):
        return write(
            request,
            u,
            idempotency_key,
            body.model_dump(mode="json"),
            lambda c, _: plans.schedule(c, u["id"], incident_id, body, clock()),
        )

    @router.get("/notifications")
    def inbox(u=Depends(auth)):
        with engine.connect() as c:
            return response(
                dict(
                    items=[
                        dict(r)
                        for r in query(
                            c,
                            "SELECT id notification_id,incident_id,title,body,created_at,acknowledged_at FROM notifications WHERE farmer_id=:o ORDER BY created_at DESC",
                            o=u["id"],
                        ).mappings()
                    ]
                )
            )

    @router.get("/conversations/{conversation_id}/messages")
    def history(
        conversation_id: UUID,
        after_seq: int = 0,
        u=Depends(scope_get_messages),
    ):
        with engine.connect() as c:
            d.require(
                one(
                    c,
                    "SELECT id FROM conversations WHERE id=:t AND farmer_id=:o",
                    t=conversation_id,
                    o=u["id"],
                )
            )
            rows = query(
                c,
                "SELECT payload,seq FROM messages WHERE conversation_id=:t AND farmer_id=:o AND seq>:s ORDER BY seq LIMIT 51",
                t=conversation_id,
                o=u["id"],
                s=after_seq,
            ).all()
            items = [dict(r.payload, seq=r.seq) for r in rows[:50]]
            return response(
                dict(
                    items=items,
                    next_seq=items[-1]["seq"] if items else after_seq,
                    has_more=len(rows) > 50,
                )
            )

    @router.post("/push/subscriptions")
    def subscribe(
        request: Request,
        body: Subscription,
        idempotency_key: UUID = Header(),
        u=Depends(auth),
    ):
        data = body.model_dump()

        def save(c, _):
            # Only a recorder consumes this data. Never contact a submitted URL.
            sub = query(
                c,
                """INSERT INTO push_subscriptions(farmer_id,endpoint,keys) VALUES(:o,:endpoint,:keys)
                ON CONFLICT(endpoint) DO UPDATE SET keys=excluded.keys,enabled=true
                WHERE push_subscriptions.farmer_id=excluded.farmer_id RETURNING id""",
                o=u["id"],
                **data,
            ).scalar()
            if not sub:
                d.conflict()
            return dict(subscription_id=sub)

        return write(request, u, idempotency_key, data, save)

    @router.delete("/push/subscriptions/{subscription_id}")
    def remove(
        request: Request,
        subscription_id: UUID,
        idempotency_key: UUID = Header(),
        u=Depends(auth),
    ):
        def disable(c, _):
            return d.require(
                one(
                    c,
                    "DELETE FROM push_subscriptions WHERE farmer_id=:o AND id=:s RETURNING id subscription_id",
                    o=u["id"],
                    s=subscription_id,
                )
            )

        return write(request, u, idempotency_key, {}, disable)

    @router.post("/notifications/{notification_id}/ack")
    def acknowledge(
        request: Request,
        notification_id: UUID,
        body: Empty,
        idempotency_key: UUID = Header(),
        u=Depends(auth),
    ):
        def ack(c, _):
            return d.require(
                one(
                    c,
                    "UPDATE notifications SET acknowledged_at=coalesce(acknowledged_at,now()) WHERE farmer_id=:o AND id=:n RETURNING id notification_id,acknowledged_at",
                    o=u["id"],
                    n=notification_id,
                )
            )

        return write(request, u, idempotency_key, {}, ack)

    @router.post("/ws-ticket")
    def ticket(request: Request, idempotency_key: UUID = Header(), u=Depends(auth)):
        # Deterministic secret enables receipt replay without storing the raw ticket.
        import hmac

        raw = hmac.digest(key, f"{u['id']}:{idempotency_key}".encode(), "sha256").hex()

        def issue(c, _):
            end = datetime.fromtimestamp(u["exp"], UTC)
            expires = min(end, datetime.now(UTC) + timedelta(seconds=30))
            query(
                c,
                "INSERT INTO tickets VALUES(:h,:o,:e,:s)",
                h=digest(raw),
                o=u["id"],
                e=expires,
                s=end,
            )
            return dict(expires_at=expires)

        result = write(request, u, idempotency_key, {}, issue)
        return response(dict(json.loads(result.body)["data"], ticket=raw))

    @app.websocket("/ws/v1")
    async def socket(ws: WebSocket, ticket: str):
        if ws.headers.get("origin") != origin:
            return await ws.close(code=1008)
        cid = uuid4()
        with engine.begin() as c:
            row = one(
                c,
                "DELETE FROM tickets WHERE hash=:h AND expires_at>now() RETURNING farmer_id,session_end",
                h=digest(ticket),
            )
            if row:
                query(
                    c,
                    "INSERT INTO websocket_connections VALUES(:id,:farmer_id,:inst,:session_end)",
                    id=cid,
                    inst=instance,
                    **row,
                )
        if not row:
            return await ws.close(code=1008)
        owner = row["farmer_id"]
        end = row["session_end"].timestamp()
        try:
            await ws.accept()
            live[cid] = (owner, ws, end)
            while True:
                raw = await asyncio.wait_for(
                    ws.receive_text(), max(0, end - time.time())
                )
                if len(raw) > 16384:
                    return await ws.close(code=1009)
                try:
                    frame = incoming.validate_json(raw).model_dump(mode="json")
                    with engine.begin() as c:
                        seq, _ = d.save_turn(
                            c, owner, frame, frame["incident_id"], now=clock()
                        )
                    await ws.send_json(
                        dict(
                            type="ACK",
                            message_id=frame["message_id"],
                            conversation_id=frame["conversation_id"],
                            seq=seq,
                            status="ACCEPTED",
                        )
                    )
                except (ValidationError, HTTPException) as exc:
                    await ws.send_json(
                        dict(
                            type="ERROR",
                            code="CONFLICT"
                            if getattr(exc, "status_code", 0) == 409
                            else "INVALID_MESSAGE",
                            message="Check message and thread",
                            retryable=False,
                        )
                    )
        except TimeoutError:
            await ws.close(code=1008)
        except WebSocketDisconnect:
            pass
        finally:
            live.pop(cid, None)
            with engine.begin() as c:
                query(c, "DELETE FROM websocket_connections WHERE id=:id", id=cid)

    @app.post("/internal/v1/deliveries")
    async def callback(
        request: Request, body: Callback, authorization: str = Depends(credentials)
    ):
        if worker_key is not None:
            claims = verify(engine, worker_key, authorization, request, "deliver", body)
        else:
            try:
                claims = jwt.decode(
                    authorization.removeprefix("Bearer "),
                    key,
                    algorithms=["HS256"],
                    issuer="local-simulation",
                    audience="s1-worker",
                    options={
                        "require": ["exp", "sub", "incident", "farmer", "operation"]
                    },
                )
            except jwt.InvalidTokenError as exc:
                raise HTTPException(401) from exc
        if (
            not authorization.startswith("Bearer ")
            or claims["operation"] != "deliver"
            or claims["sub"] != "worker"
            or claims["farmer"] != str(body.farmer_id)
        ):
            raise HTTPException(403)
        frame = body.frame.model_dump(mode="json", exclude_unset=True)
        with engine.begin() as c:
            transient = frame["type"] in ("AGENT_STATUS", "AGENT_CHUNK")
            query(c, "SELECT id FROM farmers WHERE id=:o FOR UPDATE", o=body.farmer_id)
            context = d.require(
                d.incident(
                    c,
                    body.farmer_id,
                    "i.id=:i AND t.id=:t",
                    i=claims["incident"],
                    t=frame["conversation_id"],
                )
            )
            linked = frame.get("plan_id")
            if bool(linked) != (frame.get("plan_version") is not None):
                raise HTTPException(422)
            show = True
            if linked:
                ref = d.require(
                    one(
                        c,
                        "SELECT status FROM protection_plans WHERE plan_id=:p AND version=:v AND incident_id=:i",
                        p=linked,
                        v=frame["plan_version"],
                        i=claims["incident"],
                    )
                )
                show = ref["status"] == "ACTIVE"
            if transient:
                show = context["status"] == "OPEN" and not one(
                    c,
                    "SELECT 1 FROM messages WHERE farmer_id=:o AND id=:m",
                    o=body.farmer_id,
                    m=frame["message_id"],
                )
            else:
                if worker_key is not None:
                    # A callback is a notification of an already committed frame.
                    saved = one(
                        c,
                        """SELECT body FROM m2_outbox
                        WHERE id=:d AND farmer=:f""",
                        d=str(body.delivery_id),
                        f=str(body.farmer_id),
                    )
                    if not saved or json.loads(saved["body"])["type"] != frame["type"]:
                        d.conflict()
                    if (
                        type(body.frame).model_validate_json(saved["body"])
                        != body.frame
                    ):
                        d.conflict()
                    # Preserve the durable timestamp spelling (+00:00 versus Z).
                    frame = json.loads(saved["body"])
                    if frame["type"] not in ("AGENT_MESSAGE", "CONFIRMATION_REQUEST"):
                        d.conflict()
                d.save_turn(
                    c, body.farmer_id, frame, claims["incident"], True, now=clock()
                )
            result = query(
                c,
                """INSERT INTO receipts VALUES('worker','POST','deliver',:k,:h,'{}')
            ON CONFLICT DO NOTHING RETURNING key""",
                k=body.delivery_id,
                h=digest(body.model_dump_json()),
            ).first()
            if not result and query(
                c,
                "SELECT digest FROM receipts WHERE caller='worker' AND key=:k",
                k=body.delivery_id,
            ).scalar() != digest(body.model_dump_json()):
                d.conflict()
            if result and not transient:
                result = query(
                    c,
                    """INSERT INTO receipts VALUES('callback-message','POST',:path,:k,:h,'{}') ON CONFLICT DO NOTHING RETURNING key""",
                    path=str(body.farmer_id),
                    k=frame["message_id"],
                    h=digest(str(body.farmer_id) + frame["message_id"]),
                ).first()
            # A callback may have been in flight when monitoring was withdrawn.
            if publication.enabled(c) and one(
                c,
                "SELECT 1 FROM incidents WHERE id=:i AND reason='CONSENT_WITHDRAWN'",
                i=claims["incident"],
            ):
                show = False
        if result and show:
            return response(await gateway.broadcast(body.farmer_id, frame))
        return response(dict(attempted=0, failed=0))

    app.include_router(router)
    return app
