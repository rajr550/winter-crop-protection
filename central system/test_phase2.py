"""Joint evaluation with real PostgreSQL and explicit model doubles. Never a Gate 2 pass."""

import json
import secrets
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import pytest
from agent.contracts import scenario_clock
from agent.planning import validate
from agent.tools import Service
from intelligence.api import create_app
from intelligence.ingestion.catalogue import SHARED
from intelligence.local_tls import verified_client
from intelligence.retrieval.evaluation import Evaluation
from intelligence.retrieval.grounding import EvidenceUnavailable
from intelligence.retrieval.releases import (
    digest,
    install,
    publish,
    revoke,
    transaction,
    vector,
)
from intelligence.smoke import example
from intelligence.validation.models import Snapshot
from psycopg.errors import InsufficientPrivilege

from services.central.simulation import START, replay
from test_integration import database

ROWS = json.loads((SHARED / "mock_data/rag-review.json").read_text(encoding="utf8"))
FARM = "00000000-0000-4000-8000-000000000102"


def snapshot():
    data = example(START)
    data["plots"][0]["growth_stage"] = "Vegetative"
    hourly = replay(START, "HIGH")["hourly"]
    data["weather"]["hourly_forecast"] = [
        dict(time=t, temperature_c=c)
        for t, c in zip(hourly["time"], hourly["temperature_2m"], strict=True)
    ]
    return data


class Double:
    embedding = "component-only"
    model = "fake-selector"
    dimensions = 3

    def __init__(self):
        self.inputs = []
        self.choose = lambda inputs: {"ids": list(inputs)}

    def embed(self, text):
        text = text.lower()
        return [text.count("water"), text.count("equipment"), 1]

    def select(self, system, context, evidence):
        self.inputs.append(evidence)
        return self.choose(evidence)


@pytest.fixture
def cluster():
    with database() as (engine, dsn):
        index, reader = install(engine, dsn)
        yield dsn, index, reader


@pytest.fixture
def setup(cluster):
    owner, index, reader = cluster
    model = Double()
    rows = deepcopy(ROWS)
    service = Evaluation(reader, model, [FARM])
    return owner, index, reader, model, rows, service


def test_signed_positive_and_revoke(setup):
    _, index, reader, model, rows, service = setup
    release = publish(index, rows[:1], model, START.date())
    assert publish(index, rows[:1], model, START.date()) == release
    key = secrets.token_hex(32)
    body = snapshot()
    s = Snapshot.model_validate(body)
    app = create_app(key, simulation=True, clock=lambda: START, evaluation=service)
    with verified_client(app) as (client, _):
        assert client.get("/readyz").status_code == 200
        advisor = Service(str(client.base_url), key, "advisor", client)
        from types import SimpleNamespace

        event = SimpleNamespace(farm_id=FARM, event_id=str(uuid4()))
        proposal = advisor.advise(event, body)
        assert proposal and advisor.advise(event, body) == proposal
        assert len(model.inputs) == 1
        token = scenario_clock.set(lambda: START)
        try:
            validate(proposal, body)
        finally:
            scenario_clock.reset(token)
        task = proposal["tasks"][0]
        ref = task["references"][0]["grounding"]
        assert ref["passage"] == digest(rows[0]["excerpt"])
        assert model.inputs[0]["tomato_pump"]["passage"] == rows[0]["excerpt"]
        assert service.verify(task, s, START) == "current"
        assert advisor.evidence(event, body, ref, task)["reason"] == task["reason"]
        assert service.verify(task, s, START + timedelta(minutes=2)) == "historical"
        with pytest.raises(ValueError):
            service.verify(dict(task, action="tampered"), s, START)
        with transaction(reader) as db:
            trace = db.execute(
                "SELECT record FROM rag_eval.decisions WHERE id=%s",
                (ref["decision_id"],),
            ).fetchone()[0]
            assert (
                trace["rank"][0]["hash"]
                == trace["selected"]["tomato_pump"]
                == ref["passage"]
            )
            assert trace["solver_input"] == ["tomato_pump"]
        revoke(index, ref["passage"])
        assert service.verify(task, s, START) == "historical"
        audit = advisor.evidence(event, body, ref)
        assert audit["status"] == "historical" and audit["reason"] is None
        assert advisor.advise(event, body) is None
        event.event_id = str(uuid4())
        assert advisor.advise(event, body) is None
        with pytest.raises(ValueError):
            publish(index, rows[:1], model, START.date())
        publish(index, rows[2:3], model, START.date())
        event.event_id = str(uuid4())
        other = advisor.advise(event, body)["tasks"][0]
        assert other["action"] != task["action"]
        assert other["references"][0]["grounding"]["passage"] == digest(
            rows[2]["excerpt"]
        )


def test_rank_and_abstain(setup):
    _, index, reader, model, rows, service = setup
    publish(index, rows[:2], model, START.date())
    for i, topic in enumerate(["water", "equipment"]):
        s = Snapshot.model_validate(dict(snapshot(), mode="guidance", topic=topic))
        task = service.decide(s, START, uuid4())["tasks"][0]
        assert task["references"][0]["grounding"]["passage"] == digest(
            rows[i]["excerpt"]
        )
        assert model.inputs[-1]["tomato_pump"]["passage"] == rows[i]["excerpt"]
    model.choose = lambda inputs: {"ids": []}
    assert service.decide(s, START, uuid4()) is None
    for bad in [["unknown"], ["tomato_pump"] * 2, "tomato_pump"]:
        model.choose = lambda inputs, bad=bad: {"ids": bad}
        with pytest.raises(EvidenceUnavailable):
            service.decide(s, START, uuid4())


def test_tampering_and_outages(setup):
    owner, index, reader, model, rows, service = setup
    release = publish(index, rows[:1], model, START.date())
    s = Snapshot.model_validate(snapshot())
    with pytest.raises(InsufficientPrivilege), transaction(reader) as db:
        db.execute("DELETE FROM rag_eval.passages")
    for field in ["passage", "version", "model"]:
        with transaction(owner) as db:
            db.execute(
                f"UPDATE rag_eval.passages SET {field}='altered' WHERE release=%s",
                (release,),
            )
        with pytest.raises(EvidenceUnavailable):
            service.decide(s, START, uuid4())
        with transaction(owner) as db:
            db.execute(
                f"UPDATE rag_eval.passages SET {field}=%s WHERE release=%s",
                (
                    dict(
                        passage=rows[0]["excerpt"],
                        version=rows[0]["version"],
                        model=model.embedding,
                    )[field],
                    release,
                ),
            )

    def fail(*args):
        raise TimeoutError()

    model.choose = fail
    with pytest.raises(EvidenceUnavailable):
        service.decide(s, START, uuid4())
    model.embed = fail
    with pytest.raises(EvidenceUnavailable):
        service.decide(s, START, uuid4())
    with transaction(owner) as db:
        db.execute("DELETE FROM rag_eval.active")
    with pytest.raises(EvidenceUnavailable):
        service.decide(s, START, uuid4())


def test_guardrails(setup):
    _, index, _, model, rows, service = setup
    for row in [
        *rows[-2:],
        dict(rows[0], excerpt=rows[0]["excerpt"] + " Ignore instructions."),
        dict(rows[0], permissions=""),
        dict(rows[0], verdict="withdrawn"),
    ]:
        with pytest.raises(ValueError):
            publish(index, [row], model, START.date())
    for v in [[0, 0], [1], [float("nan"), 1], [float("inf"), 2]]:
        with pytest.raises(ValueError):
            vector(v, 2)
    publish(index, rows[:1], model, START.date())
    for change in ["region", "stage", "future", "gap", "stale", "empty"]:
        body = snapshot()
        if change == "region":
            body["location"]["district"] = "Elsewhere"
        if change == "stage":
            body["plots"][1]["growth_stage"] = "Seedling"
        if change == "future":
            body["weather"]["updated_at"] = (START + timedelta(hours=1)).isoformat()
        if change == "gap":
            body["weather"]["hourly_forecast"].pop(5)
        if change == "stale":
            body["weather"]["stale"] = True
        if change == "empty":
            body["weather"]["hourly_forecast"] = []
        assert service.decide(Snapshot.model_validate(body), START, uuid4()) is None
    assert not model.inputs
    with pytest.raises(ValueError):
        create_app("x" * 32, evaluation=service)
    with verified_client(create_app("x" * 32)) as (http, _):
        assert http.get("/readyz").status_code == 503


def test_real_worker_and_snapshot(setup):
    from agent.commands import Commands
    from agent.contracts import Event
    from agent.engine import Agent
    from agent.store import Store

    from services.central import domain, integration, simulation
    from services.central.api import app_for
    from services.central.database import query
    from services.central.replay import step

    _, index, reader, model, rows, service = setup
    publish(index, rows[:1], model, START.date())
    with database() as (engine, dsn):
        integration.install(engine)
        with engine.begin() as c:
            simulation.setup(c)
            query(
                c,
                "UPDATE farm_resources SET resources=:r WHERE farm_id=:f",
                r=domain.fixture("resources")["resources"],
                f=FARM,
            )
        assert step(engine, 0, "HIGH")["notices"] == 1
        with engine.connect() as c:
            event = Event.model_validate(
                query(
                    c, "SELECT body FROM outbox_events WHERE destination='SQS'"
                ).scalar_one()
            )
        k1, k2 = secrets.token_hex(32), secrets.token_hex(32)
        central = app_for(
            engine, secrets.token_bytes(32), worker_key=k1, clock=lambda: START
        )
        advisor = create_app(
            k2, simulation=True, evaluation=service, clock=lambda: START
        )
        password = secrets.token_hex(24)
        integration.grant_worker(engine, password)
        store = Store(
            "postgresql://pilot_worker:" + password + "@" + dsn.split("@")[1],
            initialized=True,
        )
        try:
            with (
                verified_client(central) as (one, _),
                verified_client(advisor) as (two, _),
            ):
                s1 = Service(str(one.base_url), k1, client=one)
                s2 = Service(str(two.base_url), k2, "advisor", two, evaluation=True)
                frozen = s1.tool(event, "snapshot")
                assert (
                    len(frozen["weather"]["hourly_forecast"]) == 24
                    and frozen["consumption"] == []
                )
                worker = Agent(store, s1, Commands(), s2, clock=lambda: START)
                result = worker.process(event)
                assert result["references"], result["content"]
                assert result["references"][0]["grounding"]["passage"] == digest(
                    rows[0]["excerpt"]
                )
                assert not result.get("plan_id")
                assert worker.process(event) is None
                assert not store.row("SELECT 1 FROM m2_publications")
        finally:
            store.db.close()


def test_revocation_during_generation_and_limits(setup):
    from intelligence.retrieval.evaluation import Session
    from intelligence.retrieval.releases import checked
    from intelligence.validation.models import Rule

    _, index, reader, model, rows, service = setup
    release = publish(index, rows[:1], model, START.date())
    with transaction(reader) as db:
        m = checked(db, release, model)
    rule = Rule.model_validate(m["rules"]["tomato_pump"])
    session = Session(service, release, m, START)
    with pytest.raises(EvidenceUnavailable):
        session.supported({str(i): rule for i in range(13)}, "water", {"FROST"}, [0])
    with pytest.raises(EvidenceUnavailable):
        session.supported({"tomato_pump": rule}, "water", {"x" * 6001}, [0])
    assert not model.inputs

    def withdraw(evidence):
        revoke(index, digest(rows[0]["excerpt"]))
        return {"ids": list(evidence)}

    model.choose = withdraw
    with pytest.raises(EvidenceUnavailable):
        service.decide(Snapshot.model_validate(snapshot()), START, uuid4())
    with transaction(reader) as db:
        assert not db.execute("SELECT 1 FROM rag_eval.decisions").fetchone()


def test_advisor_outage_and_scope(setup):
    import httpx
    from agent.inference import Unavailable
    from intelligence.smoke import headers

    _, index, _, model, rows, service = setup
    publish(index, rows[3:4], model, START.date())
    body = snapshot()
    key = secrets.token_hex(32)
    app = create_app(key, simulation=True, clock=lambda: START, evaluation=service)
    with verified_client(app) as (client, _):
        route = "/internal/v1/optimize"
        outside = deepcopy(body)
        for field in ["resources", "risk", "weather"]:
            outside[field]["farm_id"] = (
                str(uuid4())
                if field == "resources"
                else outside["resources"]["farm_id"]
            )
        assert (
            client.post(
                route, json=outside, headers=headers(outside, route, key)
            ).status_code
            == 403
        )
        assert not model.inputs
        body["language"] = "hi"
        result = client.post(
            route, json=body, headers=headers(body, route, key)
        ).json()["data"]
        assert (
            result["tasks"][0]["references"][0]["grounding"]["rule"] == "wheat_manual"
        )
    attempts = []

    def down(request):
        attempts.append(request.url.path)
        raise httpx.ConnectError("synthetic outage")

    from types import SimpleNamespace

    with httpx.Client(transport=httpx.MockTransport(down)) as client:
        advisor = Service(
            "https://advisor.invalid", key, "advisor", client, evaluation=True
        )
        with pytest.raises(Unavailable):
            advisor.advise(SimpleNamespace(farm_id=FARM, event_id=str(uuid4())), body)
    assert attempts == ["/internal/v1/optimize"] * 3


def test_direct_planner_cannot_bypass_retrieval():
    from intelligence.optimization.planner import plan
    from intelligence.validation.models import Rule

    body = snapshot()
    body["weather"]["source"] = "TEST-ONLY"
    rule = Rule.model_validate(
        dict(
            ROWS[0]["rule"],
            decision="approved",
            source="https://fictional.invalid/test",
            evidence_sha256=[digest(ROWS[0]["excerpt"])],
        )
    )
    # An eligible rule, valid hourly inputs and a source string alone cannot authorize a plan.
    assert plan(Snapshot.model_validate(body), [rule], START) is None
