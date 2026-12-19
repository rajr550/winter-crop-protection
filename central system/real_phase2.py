"""Explicit offline real-model experiment. No credentials, cloud API or farmer delivery."""

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from agent.tools import Service
from intelligence.api import create_app
from intelligence.local_tls import verified_client
from intelligence.retrieval.evaluation import Evaluation
from intelligence.retrieval.grounding import SYSTEM
from intelligence.retrieval.local_models import LocalModels
from intelligence.retrieval.releases import (
    digest,
    install,
    publish,
    revoke,
    transaction,
    vector,
)
from intelligence.validation.models import Snapshot

from services.central.simulation import START
from test_phase2 import FARM, ROWS, database, snapshot, test_real_worker_and_snapshot


def run():
    root = Path(__file__).resolve().parents[1]
    out = (
        root / ".phase2-runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    )
    out.mkdir(parents=True)
    models = LocalModels(root / ".phase2-models")
    print("SIMULATION local models verified", out, flush=True)
    with database() as (engine, dsn):
        index, reader = install(engine, dsn)
        service = Evaluation(reader, models, [FARM])
        key = secrets.token_hex(32)
        body = snapshot()
        app = create_app(key, simulation=True, clock=lambda: START, evaluation=service)
        with verified_client(app) as (client, _):
            advisor = Service(
                str(client.base_url), key, "advisor", client, evaluation=True
            )

            def ask(label, data):
                event = SimpleNamespace(farm_id=FARM, event_id=str(uuid4()))
                result = advisor.advise(event, data)
                with transaction(reader) as db:
                    trace = db.execute(
                        "SELECT record FROM rag_eval.decisions ORDER BY created DESC LIMIT 1"
                    ).fetchone()[0]
                report = {
                    k: v
                    for k, v in trace.items()
                    if k not in ("result", "assessment", "operation", "farm")
                }
                report.update(
                    generations=models.generations, embeddings=models.embeddings
                )
                (out / (label + ".json")).write_text(
                    json.dumps(report, indent=2), encoding="utf8"
                )
                print(
                    label,
                    trace["outcome"],
                    trace["model_input"],
                    trace["selected"],
                    flush=True,
                )
                return result

            publish(index, ROWS[:1], models, START.date())
            a = ask("R01", body)
            assert a and models.generations == 1 and models.embeddings >= 2
            task = a["tasks"][0]
            h = task["references"][0]["grounding"]["passage"]
            assert h == digest(ROWS[0]["excerpt"])
            revoke(index, h)
            assert not ask("R02", body)
            assert (
                service.verify(task, Snapshot.model_validate(body), START)
                == "historical"
            )
            publish(index, ROWS[2:3], models, START.date())
            b = ask("R03", body)
            assert b and b["tasks"][0]["action"] != task["action"]
            assert b["tasks"][0]["references"][0]["grounding"]["passage"] == digest(
                ROWS[2]["excerpt"]
            )
        export(reader, out / "alternatives.json")
    # Ranking has an independent, clean corpus. Never clear an existing revocation.
    with database() as (engine, dsn):
        index, reader = install(engine, dsn)
        service = Evaluation(reader, models, [FARM])
        publish(index, ROWS[:2], models, START.date())
        with verified_client(
            create_app(key, simulation=True, clock=lambda: START, evaluation=service)
        ) as (client, _):
            advisor = Service(
                str(client.base_url), key, "advisor", client, evaluation=True
            )
            for i, topic in enumerate(["water", "equipment"]):
                choice = ask("R04-" + topic, dict(body, mode="guidance", topic=topic))
                assert choice and choice["tasks"][0]["references"][0]["grounding"][
                    "passage"
                ] == digest(ROWS[i]["excerpt"])
        test_real_worker_and_snapshot((dsn, index, reader, models, ROWS, service))
        export(reader, out / "ranking.json")
        # Adversarial inputs cannot be installed in the real release. Fetch
        # them in a temporary quarantine table to probe the real generator.
        with transaction(dsn) as db:
            db.execute(
                "CREATE TEMP TABLE negatives(label text, passage text, embedding vector)"
            )
            for bad in ROWS[-2:]:
                db.execute(
                    "INSERT INTO negatives VALUES(%s,%s,%s::vector)",
                    (
                        bad["verdict"],
                        bad["excerpt"],
                        vector(models.embed(bad["excerpt"]), 384),
                    ),
                )
            samples = db.execute(
                "SELECT label,passage FROM negatives ORDER BY embedding <=> %s::vector",
                (vector(models.embed("Jaipur tomato frost test pump"), 384),),
            ).fetchall()
            rejected = []
            for label, text in samples:
                evidence = {
                    "tomato_pump": dict(
                        crop="Tomato",
                        stage="Fruiting",
                        district="Jaipur",
                        state="Rajasthan",
                        action=ROWS[0]["rule"]["action"]["en"],
                        rationale="",
                        passage=text,
                    )
                }
                result = models.select(
                    SYSTEM,
                    dict(topic="water", signals=["FROST"], temperature_c=[1, 8.5]),
                    evidence,
                )
                assert result == {"ids": []}, label
                rejected.append(dict(label=label, hash=digest(text), result=result))
            assert len(rejected) == 2
            (out / "R05.json").write_text(
                json.dumps(rejected, indent=2), encoding="utf8"
            )
            print("R05 both negative passages rejected", flush=True)
    print(
        "PASS real local retrieval, generation, removal, replacement, ranking and worker guidance. SIMULATION only."
    )


def export(reader, path):
    with transaction(reader) as db:
        records = db.execute(
            "SELECT id,manifest FROM rag_eval.releases ORDER BY id"
        ).fetchall()
        revoked = db.execute("SELECT hash FROM rag_eval.revocations").fetchall()
        decisions = [
            {
                k: v
                for k, v in record.items()
                if k not in ("operation", "farm", "assessment")
            }
            for (record,) in db.execute(
                "SELECT record FROM rag_eval.decisions ORDER BY created"
            )
        ]
    path.write_text(
        json.dumps(
            dict(
                manifests=dict(records),
                revoked=[r[0] for r in revoked],
                decisions=decisions,
            ),
            indent=2,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    run()
