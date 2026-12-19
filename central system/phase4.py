"""Offline Gate 4. The driver controls time and transport faults, never agent output."""

import json
import os
import secrets
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

import boto3
import psycopg
from agent import worker
from agent.commands import Commands
from agent.contracts import Event
from agent.engine import Agent
from agent.store import Store
from agent.tools import Service
from intelligence.api import create_app
from intelligence.local_tls import verified_client
from intelligence.retrieval.evaluation import Evaluation
from intelligence.retrieval.local_models import LocalModels
from intelligence.retrieval.releases import install, publish
from moto import mock_aws
from sqlalchemy import create_engine

from real_phase3 import trace
from services.central import (
    delivery,
    domain,
    integration,
    monitor,
    publication,
    simulation,
)
from services.central.api import app_for
from services.central.database import query
from services.central.demo import seed
from services.central.simulation import START
from test_phase2 import ROWS, database
from test_phase3 import Pilot, journey

API = "/api/v1"
MIN = timedelta(minutes=1)


class Measured(LocalModels):
    def __init__(self):
        super().__init__(Path("..").resolve() / ".phase2-models")
        self.selection_seconds = []
        self.embedding_seconds = []

    def select(self, *args, **kw):
        start = monotonic()
        try:
            return super().select(*args, **kw)
        finally:
            self.selection_seconds.append(round(monotonic() - start, 4))

    def embed(self, text):
        start = monotonic()
        result = super().embed(text)
        self.embedding_seconds.append(round(monotonic() - start, 4))
        return result


def fifo(queue):
    dlq = queue.create_queue(QueueName="review.fifo", Attributes={"FifoQueue": "true"})[
        "QueueUrl"
    ]
    arn = queue.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])[
        "Attributes"
    ]["QueueArn"]
    url = queue.create_queue(
        QueueName="joint.fifo",
        Attributes={
            "FifoQueue": "true",
            "RedrivePolicy": json.dumps(
                dict(deadLetterTargetArn=arn, maxReceiveCount=3)
            ),
        },
    )["QueueUrl"]
    return url, dlq


class Joint(Pilot):
    @contextmanager
    def running(self, models, *, queue_binding=None):
        with database() as (engine, dsn), ExitStack() as stack:
            self.engine, self.dsn, self.stack, self.now = engine, dsn, stack, START
            self.metrics = {"consumers": [0, 0], "timeline": [], "response_seconds": []}
            self.frames, self.traffic = [], []
            self.turn = 0
            self.metrics["outbox_age_seconds"] = []
            self.metrics["queue_age_seconds"] = []
            self.key = secrets.token_bytes(32)
            self.k1, self.k2 = secrets.token_hex(32), secrets.token_hex(32)
            integration.install(engine)
            self.index, self.reader = install(engine, dsn)
            publication.install(engine)
            self.release = publish(self.index, ROWS[:3], models, START.date())
            assert (
                self.sql(
                    "SELECT count(*) FROM rag_eval.passages WHERE vector_dims(embedding)>0"
                )
                == 3
            )
            self.metrics.update(
                postgres=self.sql("SHOW server_version"),
                vector=self.sql(
                    "SELECT extversion FROM pg_extension WHERE extname='vector'"
                ),
                release=self.release,
            )
            password = secrets.token_hex(24)
            integration.grant_worker(engine, password)
            self.writer = (
                "postgresql://pilot_worker:" + password + "@" + dsn.split("@")[1]
            )
            with engine.begin() as c:
                seed(c, warning=False)
            self.external_fifo = queue_binding is not None
            if self.external_fifo:
                self.queue, self.url = queue_binding.sqs, queue_binding.url
            else:
                stack.enter_context(mock_aws())
                self.queue = boto3.client("sqs", region_name="us-east-1")
                self.url, self.dlq = fifo(self.queue)
            self.sender = delivery.sqs_sender(self.queue, self.url)
            self.models = models
            self.servers = stack.enter_context(ExitStack())
            self.start_api()
            assert (
                not self.call(API + "/farms")["items"]
                and not self.call(API + "/dashboard")["farm_id"]
            )
            assert not self.sql("SELECT count(*) FROM incidents")
            self.farm = register(self)
            self.res = API + "/farms/" + self.farm + "/resources"
            self.opt = API + "/farms/" + self.farm + "/monitoring-consent"
            assert self.call(self.opt, "POST", {})["monitoring"]
            with engine.begin() as c:
                query(
                    c,
                    "INSERT INTO pilot_power VALUES(:f,:n,:end)",
                    f=self.farm,
                    n=START,
                    end=START + 1440 * MIN,
                )
            self.brain = stack.enter_context(ExitStack())
            self.start_brain()
            yield self

    def start_api(self):
        self.app = app_for(
            self.engine, self.key, worker_key=self.k1, clock=lambda: self.now
        )
        self.http, self.gateway = self.servers.enter_context(verified_client(self.app))
        self.http.event_hooks["response"].append(self.observe)
        self.sockets = self.servers.enter_context(ExitStack())
        assert (
            self.call("/health/live")["alive"] and self.call("/health/ready")["ready"]
        )
        self.central = Service(str(self.http.base_url), self.k1, client=self.http)

    def start_brain(self):
        self.advisor = Evaluation(self.reader, self.models, [self.farm])
        app = create_app(
            self.k2, simulation=True, clock=lambda: self.now, evaluation=self.advisor
        )
        client, _ = self.brain.enter_context(verified_client(app))
        assert (
            client.get("/healthz").status_code
            == client.get("/readyz").status_code
            == 200
        )
        self.consumers = []
        for _ in range(2):
            store = Store(self.writer, initialized=True)
            self.brain.callback(store.db.close)
            advisor = Service(
                str(client.base_url),
                self.k2,
                "advisor",
                client,
                evaluation=True,
                publish_grounded=True,
            )
            self.consumers.append(
                Agent(store, self.central, Commands(), advisor, clock=lambda: self.now)
            )
        self.agent = self.consumers[0]
        self.store = self.agent.store

    def start(self, checkpoint=False):
        self.connect()
        stock = domain.fixture("resources")["resources"]
        assert (
            self.call(self.res, "PATCH", dict(stock, resource_version=1))["version"]
            == 2
        )
        if checkpoint:
            self.call(self.res, "PATCH", dict(resource_version=2, budget_inr=3900))
            self.consume("RESOURCE_UPDATED", reply=False)
        self.call(API + "/push/subscriptions", "POST", domain.fixture("subscription"))
        # F01. No worker connections or model endpoint exist while HIGH is assessed.
        self.brain.close()
        t = monotonic()
        self.tick(0, "HIGH")
        notice = self.call(API + "/notifications")["items"][0]
        self.metrics["inbox_seconds"] = round(monotonic() - t, 4)
        self.iid = str(self.sql("SELECT id FROM incidents"))
        self.tid = str(
            self.sql("SELECT id FROM conversations WHERE incident_id=:i", i=self.iid)
        )
        self.path = API + "/incidents/" + self.iid + "/plan"
        self.history = API + "/conversations/" + self.tid + "/messages"
        assert self.call(self.path) is None and not self.call(self.history)["items"]
        assert self.sql("SELECT count(*) FROM rag_eval.decisions") == 0
        self.warning = self.sync("RISK_UPDATED")
        attempts = []
        assert delivery.dispatch(
            self.engine, "PUSH", lambda row: attempts.append(row["body"])
        )
        assert len(attempts) == 1 and attempts[0]["path"] == "/incidents/" + self.iid
        assert (
            self.sql("SELECT count(*) FROM notifications WHERE acknowledged_at IS NULL")
            == 1
        )
        self.notice = notice
        self.metrics["warning_before_inference"] = True
        self.start_brain()
        self.detected = t

    def tick(self, minute, label, offset=0):
        self.now = START + minute * MIN

        def load(job):
            if label is None:
                raise ValueError("synthetic outage")
            return simulation.replay(self.now, label, offset)

        monitor.tick(self.engine, lambda: self.now, "SIMULATION", load)
        risk = self.call(API + "/farms/" + self.farm + "/risk")
        self.metrics["timeline"].append(
            [minute, risk["severity"], risk["expected_start"], risk["expected_end"]]
        )
        return risk

    def consume(self, kind, *, reply=True):
        # Alternate actual pollers with separate database connections. Both share one FIFO.
        self.last = Event.model_validate(
            self.sql(
                "SELECT body FROM outbox_events WHERE destination='SQS' AND state='PENDING' ORDER BY sequence LIMIT 1"
            )
        )
        assert self.last.event_type == kind, (kind, self.last.event_type)
        # Database timestamps are real, separate from the injected forecast clock.
        self.metrics["outbox_age_seconds"].append(
            float(
                self.sql(
                    "SELECT extract(epoch FROM clock_timestamp()-min(created_at)) FROM outbox_events WHERE state='PENDING'"
                )
            )
        )
        assert delivery.dispatch(self.engine, "SQS", self.sender)
        if not self.external_fifo:
            queued = self.queue.get_queue_attributes(
                QueueUrl=self.url, AttributeNames=["ApproximateNumberOfMessages"]
            )
            assert int(queued["Attributes"]["ApproximateNumberOfMessages"]) == 1
        index = self.turn % 2
        self.turn += 1
        self.agent = self.consumers[index]
        self.store = self.agent.store
        start = monotonic()
        self.metrics["queue_age_seconds"].append(
            float(
                self.sql(
                    "SELECT extract(epoch FROM clock_timestamp()-finished_at) FROM outbox_events WHERE destination='SQS' AND event_id=:e",
                    e=self.last.event_id,
                )
            )
        )
        # Real SQS depth is approximate. Verify the committed event receipt below.
        worker.poll(self.queue, self.url, self.agent, wait_seconds=10 if self.external_fifo else 0)
        assert self.store.row(
            "SELECT 1 FROM m2_receipts WHERE event=?", self.last.event_id
        )
        self.metrics["consumers"][index] += 1
        row = self.store.row("SELECT body FROM m2_outbox WHERE delivered=0")
        if not reply:
            assert not row
            return
        assert row
        frame = json.loads(row[0])
        worker.flush(self.store, self.central)
        assert not self.store.row("SELECT 1 FROM m2_outbox WHERE delivered=0")
        assert self.clients[0].receive_json() == self.clients[1].receive_json() == frame
        self.frames.append(frame)
        self.metrics["response_seconds"].append(round(monotonic() - start, 4))
        if kind == "FROST_DETECTED" and "first_response_seconds" not in self.metrics:
            self.metrics["first_response_seconds"] = round(
                monotonic() - self.detected, 4
            )
        return frame


def register(p, who="A", unsupported=False):
    profile = domain.fixture("profile")
    p.call(
        API + "/farmers/me",
        "PUT",
        {k: profile[k] for k in ("name", "preferred_language", "location")},
        account=who,
    )
    plots = [
        {k: v for k, v in plot.items() if k != "plot_id"}
        for plot in domain.fixture("farm")["plots"]
    ]
    if unsupported:
        for plot in plots:
            plot["crop"] = "Unsupported"
    body = dict(plots=plots, total_area_acres=7, location=profile["location"])
    return p.call(API + "/farms", "POST", body, account=who, status=201)["farm_id"]


def restore(p):
    """Logical backup into a fresh database in the disposable, role-compatible cluster."""
    from urllib.parse import urlsplit

    uri = urlsplit(p.dsn)
    assert uri.hostname == "127.0.0.1" and uri.path == "/postgres"
    bins = Path(sys.prefix) / "Lib/site-packages/pgserver/pginstall/bin"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(
        PGHOST=uri.hostname,
        PGPORT=str(uri.port),
        PGUSER=uri.username,
        PGPASSWORD=uri.password,
    )
    before = p.call(p.res), p.call(p.history), p.call(p.path)
    assert p.sql("SELECT count(*) FROM websocket_connections") == 3
    assert p.sql("SELECT count(*) FROM consumption") == 1
    with TemporaryDirectory(dir=".") as tmp:
        snapshot = Path(tmp) / "snapshot.dump"
        subprocess.run(
            [bins / "pg_dump.exe", "-Fc", "-f", snapshot, "postgres"],
            env=env,
            check=True,
            timeout=90,
        )
        p.brain.close()
        p.servers.close()
        with psycopg.connect(p.dsn, autocommit=True) as conn:
            conn.execute("CREATE DATABASE recovered TEMPLATE template0")
        subprocess.run(
            [bins / "pg_restore.exe", "--exit-on-error", "-d", "recovered", snapshot],
            env=env,
            check=True,
            timeout=90,
        )
    for attr in ("reader", "index", "writer", "dsn"):
        setattr(p, attr, getattr(p, attr).rsplit("/", 1)[0] + "/recovered")
    p.engine = create_engine(p.dsn.replace("postgresql://", "postgresql+psycopg://"))
    p.stack.callback(p.engine.dispose)
    integration.install(p.engine)
    publication.install(p.engine)
    assert p.sql("SELECT release FROM rag_eval.active") == p.release
    assert p.sql("SELECT count(*) FROM websocket_connections") == 3
    p.start_api()
    assert not p.sql("SELECT count(*) FROM websocket_connections")
    p.start_brain()
    assert before == (p.call(p.res), p.call(p.history), p.call(p.path))
    assert p.sql("SELECT count(*) FROM consumption") == 1
    p.connect()
    assert p.sync("PLAN_UPDATED")["version"] == 2
    p.metrics["restored"] = {
        "ledger_before": 1,
        "ledger_after": 1,
        "stale_connections_removed": 3,
        "pending_socket_recovered": True,
    }


def continuous(p):
    fourth = journey(p)
    assert fourth["version"] == 4
    original = p.iid
    p.metrics["pump_after"] = p.call(p.res)["resources"]
    p.metrics["examples"] = {
        "dashboard": p.call(API + "/dashboard"),
        "plan": fourth,
        "messages": p.call(p.history),
        "notice": p.notice,
        "no_plan": None,
    }
    p.metrics["demo"] = [
        p.warning,
        p.frames[0],
        p.frames[-3],
        p.frames[-2],
        p.frames[-1],
    ]
    assert p.tick(15, "HIGH")["severity"] == "HIGH"
    assert p.sql("SELECT count(*) FROM notifications") == 1
    for minute, label, offset, kind in [
        (30, "HIGH", -1, "FORECAST_UPDATED"),
        (45, "CRITICAL", -1, "FROST_ESCALATED"),
        (165, None, 0, "FORECAST_UPDATED"),
        (180, "LOW", 0, "FROST_RESOLVED"),
        (240, "HIGH", 0, "FROST_DETECTED"),
    ]:
        risk = p.tick(minute, label, offset)
        assert risk["severity"] == (label or "UNKNOWN")
        if minute == 165:
            p.metrics["stale_age_seconds"] = p.sql(
                "SELECT extract(epoch FROM (:n-last_success))::int FROM weather_locations",
                n=p.now,
            )
            assert (
                p.sql("SELECT status FROM incidents WHERE id=:i", i=original) == "OPEN"
            )
        if minute == 240:
            p.iid = str(p.sql("SELECT id FROM incidents WHERE status='OPEN'"))
            assert p.iid != original
            p.tid = str(
                p.sql("SELECT id FROM conversations WHERE incident_id=:i", i=p.iid)
            )
            p.path = API + "/incidents/" + p.iid + "/plan"
            p.history = API + "/conversations/" + p.tid + "/messages"
        assert p.call(API + "/dashboard")["active_plan"] is None
        p.sync("RISK_UPDATED")
        reply = p.consume(kind)
        if label in ("HIGH", "CRITICAL"):
            assert reply.get("plan_version"), reply
            p.sync("PLAN_UPDATED")
        else:
            assert not reply.get("plan_id")
        if minute == 180:
            assert (
                p.sql("SELECT status FROM incidents WHERE id=:i", i=original)
                == "CLOSED"
            )
            p.metrics["withdrawal"] = reply
    plan = p.call(p.path)
    assert plan["version"] == 1 and not plan["tasks"][0]["required_resources"].get(
        "pump_available"
    )
    task = API + "/tasks/" + plan["tasks"][0]["task_id"]
    body = dict(status="COMPLETED", plan_version=1)
    key = str(uuid4())
    receipt = p.call(task, "PATCH", body, key=key)
    restore(p)
    assert receipt == p.call(task, "PATCH", body, key=key)
    assert p.sql("SELECT count(*) FROM consumption") == 1
    p.metrics["publications"] = trace(p)
    p.metrics["last_success"] = p.sql(
        "SELECT last_success FROM weather_locations"
    ).isoformat()
    p.metrics["pending_before_drain"] = p.sql(
        "SELECT count(*) FROM outbox_events WHERE state='PENDING'"
    )
    pushes = []
    while delivery.dispatch(p.engine, "PUSH", lambda r: pushes.append(r["body"])):
        pass
    assert len(pushes) == 1 and pushes[0]["incident_id"] == p.iid, pushes
    assert not p.sql("SELECT count(*) FROM outbox_events WHERE state='PENDING'")
    assert not p.sql("SELECT count(*) FROM outbox_events WHERE state='RECORDED'")
    assert p.call(p.opt, "DELETE")["monitoring"] is False
    assert not p.sql("SELECT count(*) FROM farms WHERE monitoring")
    assert all(p.metrics["consumers"])
    return p.metrics


def demo(folder):
    models = Measured()
    with Joint().running(models) as p:
        report = continuous(p)
        assert models.generations > 0 and models.embeddings > 0
        report.update(
            model=models.model,
            embedding=models.embedding,
            model_seconds=models.selection_seconds,
            embed_seconds=models.embedding_seconds,
            simulation=True,
            aws_calls=0,
            local_cost="unmetered",
            generation_count=models.generations,
        )
        report["budget_flags"] = [
            name
            for name, value, limit in [
                ("inbox", report["inbox_seconds"], 5),
                ("response", report["first_response_seconds"], 120),
                ("selection", max(models.selection_seconds), 90),
            ]
            if value > limit
        ]
        report["retrieval_seconds"] = p.sql(
            "SELECT jsonb_agg(record->'retrieval_seconds' ORDER BY created) FROM rag_eval.decisions"
        )
        report["put_statuses"] = [s for s, _ in p.traffic]
        report["manifest"] = p.sql(
            "SELECT manifest FROM rag_eval.releases WHERE id=:r", r=p.release
        )
        report["dlq_depth"] = int(
            p.queue.get_queue_attributes(
                QueueUrl=p.dlq, AttributeNames=["ApproximateNumberOfMessages"]
            )["Attributes"]["ApproximateNumberOfMessages"]
        )
        assert not report["dlq_depth"] and all(report["retrieval_seconds"])
        report["delivery_attempts"] = p.sql("SELECT count(*) FROM delivery_attempts")
        report["retries"] = p.sql(
            "SELECT count(*) FROM delivery_attempts WHERE attempt>1"
        )
        report["pending_after_drain"] = p.sql(
            "SELECT count(*) FROM outbox_events WHERE state='PENDING'"
        )
        report["queue_after_drain"] = p.queue.get_queue_attributes(
            QueueUrl=p.url, AttributeNames=["ApproximateNumberOfMessages"]
        )["Attributes"]
        assert int(report["queue_after_drain"]["ApproximateNumberOfMessages"]) == 0
        assert all(
            t["ref"]["decision_id"] == row["decision"]
            for row in report["publications"]
            for t in row["tasks"]
        )
        # Retain the actual pilot contract. No tickets, signing keys or endpoints.
        for name, document in [("openapi", p.app.openapi()), ("journey", report)]:
            (folder / (name + ".json")).write_text(
                json.dumps(document, ensure_ascii=False, indent=2), encoding="utf8"
            )
    print("PASS continuous local journey and restore")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    demo(Path(sys.argv[1]))
