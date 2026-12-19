"""Run isolated publication scenarios with real local inference and export synthetic evidence."""

import json
import sys
from hashlib import sha256
from pathlib import Path

from intelligence.retrieval.local_models import LocalModels

import test_phase3 as cases
from services.central.database import query


def trace(p):
    rows = []
    with p.engine.connect() as c:
        for r in query(
            c,
            """SELECT j.version,j.event_id,j.decision,d.record,p.data
          FROM pilot_publications j JOIN rag_eval.decisions d ON d.id=j.decision
          JOIN protection_plans p USING(incident_id,version) ORDER BY j.version""",
        ).mappings():
            record = r["record"]
            item = dict(
                event=str(r["event_id"]),
                decision=str(r["decision"]),
                assessment=record["assessment"],
                resources=record["resource_version"],
                version=r["version"],
                release=record["release"],
                tasks=[],
            )
            for task in r["data"]["tasks"]:
                if task["status"] != "PENDING":
                    continue
                ref = task["references"][0]["grounding"]
                assert ref["decision_id"] == item["decision"]
                passage = query(
                    c,
                    "SELECT passage FROM rag_eval.passages WHERE hash=:h AND release=:r",
                    h=ref["passage"],
                    r=ref["release"],
                ).scalar_one()
                assert (
                    sha256(passage.encode()).hexdigest()
                    == record["selected"][ref["rule"]]
                    == ref["passage"]
                )
                item["tasks"].append(
                    dict(
                        task=task["task_id"],
                        plot=task["plot_id"],
                        ref=ref,
                        passage=passage,
                        resources=task["required_resources"],
                        deadline=task["deadline"],
                    )
                )
            rows.append(item)
    return rows


def main(out, names):
    models = LocalModels(Path("..").resolve() / ".phase2-models")
    for name in names:
        lang = name if name in ("hi", "en", "mr") else "hi"
        print("Starting", name, flush=True)
        with cases.Pilot().running(models, lang=lang) as p:
            if name in ("hi", "en", "mr"):
                cases.journey(p, lang)
                resources = p.call(p.res)
                result = dict(
                    resources=resources,
                    clients=len(p.clients[:2]),
                    consumption=p.sql("SELECT count(*) FROM consumption"),
                )
            else:
                scenario = {
                    "initial": cases.initial,
                    "complete": cases.complete,
                    "replace_failed": cases.replace_failed,
                    "removal": cases.removal,
                    "lifecycle": cases.lifecycle,
                    "closure": cases.closure,
                }[name]
                outcome = scenario(p)
                result = dict(
                    outcome=outcome if name != "initial" else outcome["version"],
                    consumption=p.sql("SELECT count(*) FROM consumption"),
                    active=p.sql(
                        "SELECT count(*) FROM protection_plans WHERE status='ACTIVE'"
                    ),
                    progress=p.sql("SELECT count(*) FROM pilot_progress"),
                )
            report = dict(
                environment="SIMULATION",
                scenario=name,
                publications=trace(p),
                statuses=[s for s, _ in p.traffic],
                result=result,
                messages=[f.get("content") for f in p.frames],
            )
            (out / (name + ".json")).write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
            )
        print("Passed", name, flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
