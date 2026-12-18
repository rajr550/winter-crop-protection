from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from services.central.database import local_db, migrate, query
from services.central.demo import seed, uid
from services.central.scheduler import MINUTE, claim, fail, renew

START = datetime.fromisoformat("2026-12-18T18:00:00+05:30")


@pytest.fixture(scope="module")
def db():
    Path(".local/tests").mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=".local/tests") as tmp, local_db(tmp) as url:
        engine = migrate(url)
        try:
            yield engine
        finally:
            engine.dispose()


@pytest.fixture
def area(db):
    with db.begin() as c:
        query(c, "TRUNCATE farmers,weather_locations CASCADE")
        seed(c, warning=False)
        from services.central import domain as d

        data = d.fixture("farm")
        data["location"] = d.fixture("profile")["location"]
        d.register(c, uid(101), data, None, seed=data)
        return query(
            c, "UPDATE weather_locations SET next_check_at=:n RETURNING id", n=START
        ).scalar_one()


def test_leases(db, area):
    (old,) = claim(db, START, "SIMULATION")
    assert not claim(db, START, "SIMULATION")
    assert renew(db, old, START + MINUTE)
    assert not claim(db, START + 2 * MINUTE, "SIMULATION")
    (new,) = claim(db, START + 3 * MINUTE, "SIMULATION")
    assert not fail(db, old, START + 3 * MINUTE, "late")
    assert fail(db, new, START + 3 * MINUTE, "429", 600)
    assert not claim(db, START + 12 * MINUTE, "SIMULATION")
    assert claim(db, START + 13 * MINUTE, "SIMULATION")


def test_evidence(db, area):
    import httpx

    from services.central.simulation import replay
    from services.central.weather import bulletins, fetch, import_bulletin, normalize

    raw = replay(START, "HIGH")

    def respond(request):
        assert request.url.params["timezone"] == "GMT"
        return httpx.Response(200, json=raw)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        live = normalize(
            fetch({"point": {"latitude": 26.91, "longitude": 75.78}}, client),
            "OPEN_METEO",
            START,
        )
        assert "simulation_label" not in live["hourly_forecast"][8]
    with pytest.raises(ValueError):
        normalize(raw, "SIMULATION", START - MINUTE)
    raw["hourly"]["temperature_2m"].pop()
    with pytest.raises(ValueError):
        normalize(raw, "SIMULATION", START)
    doc = dict(
        issuer="IMD",
        publisher="IMD",
        reference="test",
        category="COLD_WAVE",
        status="ACTIVE",
        coverage=["jaipur-demo"],
        issued_at=START.isoformat(),
        valid_until=(START + 60 * MINUTE).isoformat(),
    )
    with db.begin() as c:
        assert import_bulletin(c, area, doc, START)
        assert not import_bulletin(c, area, dict(doc, publisher="NDMA"), START)
        assert len(bulletins(c, area, START)) == 1
        cancel = dict(doc, status="CANCELLED", issued_at=(START + MINUTE).isoformat())
        assert import_bulletin(c, area, cancel, START + MINUTE)
        assert not bulletins(c, area, START + MINUTE)


def test_gate_two(db, area):
    import secrets

    from fastapi.testclient import TestClient

    from services.central.api import app_for
    from services.central.demo import token
    from services.central.replay import STEPS, step

    key = secrets.token_bytes(32)
    with TestClient(app_for(db, key)) as client:
        rows = []
        for minute, label in STEPS:
            row = step(db, minute, label)
            rows.append(row)
            result = client.get(
                "/api/v1/dashboard",
                headers={"Authorization": "Bearer " + token(key, "A")},
            ).json()["data"]
            assert result["frost"]["risk"] == row["severity"]
            assert result["weather"]["stale"] == (label is None)
        assert [r["severity"] for r in rows] == [
            "LOW",
            "HIGH",
            "HIGH",
            "CRITICAL",
            "UNKNOWN",
            "LOW",
        ]
        assert [r["revision"] for r in rows] == [None, 1, 1, 2, 3, 4]
        assert [r["events"] for r in rows] == [0, 1, 1, 2, 3, 4]
        assert all(r["notices"] == r["events"] for r in rows)
        assert len({r["conversation"] for r in rows[1:]}) == 1
        assert rows[-2]["status"] == "OPEN" and rows[-1]["status"] == "CLOSED"
        assert result["frost"]["incident_id"] is None
    with db.connect() as c:
        assert list(
            query(
                c,
                "SELECT body->>'event_type' FROM outbox_events WHERE destination='SQS' ORDER BY sequence",
            ).scalars()
        ) == ["FROST_DETECTED", "FROST_ESCALATED", "FORECAST_UPDATED", "FROST_RESOLVED"]


def test_missing_first_run(db, area):
    from services.central.replay import step

    row = step(db, 0, None)
    assert row["severity"] == "UNKNOWN" and row["events"] == 0
    with db.connect() as c:
        assert query(c, "SELECT next_check_at FROM weather_locations").scalar() > START


def test_fanout_and_recovery(db, area):
    from services.central import domain as d
    from services.central.monitor import accept, drain
    from services.central.simulation import replay
    from services.central.weather import normalize

    (job,) = claim(db, START, "SIMULATION")
    assert accept(db, job, normalize(replay(START, "HIGH"), "SIMULATION", START), START)
    # Simulate a process exit immediately after storing a forecast.
    drain(db, START + MINUTE)
    with db.begin() as c:
        data = d.fixture("farm")
        data["location"] = d.fixture("profile")["location"]
        data["plots"][1]["growth_stage"] = None
        fid = d.register(c, uid(201), data, None)["farm_id"]
        query(c, "UPDATE farms SET monitoring=true WHERE id=:f", f=fid)
    drain(db, START + 2 * MINUTE)
    with db.connect() as c:
        assert query(c, "SELECT count(*) FROM weather_forecasts").scalar() == 1
        assert query(c, "SELECT count(*) FROM incidents").scalar() == 2
        risk = query(
            c, "SELECT data FROM risk_assessments WHERE farm_id=:f", f=fid
        ).scalar()
        assert risk["plot_assessments"][1]["risk_level"] == "UNKNOWN"
        assert risk["expected_start"] == "2026-12-18T20:30:00+00:00"


def test_followups_and_shift(db, area):
    from services.central.monitor import drain, tick
    from services.central.replay import step
    from services.central.simulation import replay

    step(db, 0, "HIGH")
    with db.begin() as c:
        for seq in (1, 2):
            query(
                c,
                "INSERT INTO followups(incident_id,due_at,reason,expected_seq) SELECT id,:n,'fixture',:s FROM incidents",
                n=START,
                s=seq,
            )
        query(
            c,
            "INSERT INTO followups(incident_id,due_at,reason) SELECT id,:n,'late' FROM incidents",
            n=START + 120 * MINUTE,
        )
    drain(db, START)
    drain(db, START)
    later = START + 15 * MINUTE
    tick(db, lambda: later, "SIMULATION", lambda _: replay(later, "HIGH", -1))
    assert step(db, 30, "LOW")["status"] == "CLOSED"
    with db.connect() as c:
        assert list(
            query(
                c,
                "SELECT body->>'event_type' FROM outbox_events WHERE destination='SQS' ORDER BY sequence",
            ).scalars()
        ) == ["FROST_DETECTED", "FOLLOWUP_DUE", "FORECAST_UPDATED", "FROST_RESOLVED"]
        assert (
            query(c, "SELECT count(*) FROM followups WHERE state='CANCELLED'").scalar()
            == 2
        )


def test_gap_and_older_run(db, area):
    from services.central.monitor import tick
    from services.central.risk import regional
    from services.central.simulation import replay
    from services.central.weather import normalize

    raw = replay(START, "HIGH")
    for values in raw["hourly"].values():
        values.pop(9)
    region = regional(normalize(raw, "SIMULATION", START), [], START, "jaipur-demo")
    assert len(region["windows"]) == 2 and "GAP" in region["quality"]
    tick(db, lambda: START, "SIMULATION", lambda _: raw)
    older = replay(START, "LOW")
    older["issued_at"] = (START - MINUTE).isoformat()
    tick(db, lambda: START + 15 * MINUTE, "SIMULATION", lambda _: older)
    with db.connect() as c:
        assert query(c, "SELECT failures FROM weather_locations").scalar() == 1
        assert query(c, "SELECT status FROM incidents").scalar() == "OPEN"


def test_local_change_and_midnight(db, area):
    from services.central.monitor import drain
    from services.central.replay import step

    initial = step(db, 0, "HIGH")
    with db.begin() as c:
        query(c, "UPDATE crop_cycles SET growth_stage=NULL WHERE crop='Tomato'")
    drain(db, START + MINUTE)
    with db.connect() as c:
        assert query(c, "SELECT revision FROM incidents").scalar() == 2
        assert query(c, "SELECT count(*) FROM weather_forecasts").scalar() == 1
    assert step(db, 360, "HIGH")["status"] == "OPEN"
    assert step(db, 375, "LOW")["status"] == "CLOSED"
    assert step(db, 390, "HIGH")["conversation"] != initial["conversation"]
    with db.connect() as c:
        assert (
            query(c, "SELECT count(*) FROM incidents WHERE status='OPEN'").scalar() == 1
        )


def test_stale_repeated(db, area):
    from services.central.replay import step

    step(db, 0, "HIGH")
    assert step(db, 120, None)["revision"] == 2
    assert step(db, 185, None)["revision"] == 2
    assert step(db, 190, "LOW")["status"] == "CLOSED"


def test_replay_server_checkpoint(monkeypatch):
    import json
    import sys

    import uvicorn
    from fastapi.testclient import TestClient

    from services.central.replay import main

    def inspect(app, **kwargs):
        assert kwargs["host"] == "127.0.0.1"
        tokens = json.loads((output / "replay-tokens.json").read_text())
        with TestClient(app) as client:
            result = client.get(
                "/api/v1/dashboard", headers={"Authorization": "Bearer " + tokens["A"]}
            ).json()["data"]
            assert result["frost"]["risk"] == "CRITICAL"

    monkeypatch.setattr(sys, "argv", ["replay", "--serve-step", "4"])
    monkeypatch.setattr(uvicorn, "run", inspect)
    with TemporaryDirectory(dir=".local/tests") as tmp:
        output = Path(tmp)
        monkeypatch.setattr("services.central.replay.OUTPUT", output)
        main()
