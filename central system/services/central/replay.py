"""Gate 2 runs without an agent, sender, production database or weather network."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .database import local_db, migrate, one
from .monitor import tick
from .scheduler import MINUTE
from .simulation import START, replay, setup

OUTPUT = Path(".local")
STEPS = [
    (0, "LOW"),
    (60, "HIGH"),
    (75, "HIGH"),
    (90, "CRITICAL"),
    (210, None),
    (225, "LOW"),
]


def step(engine, minute, label):
    now = START + minute * MINUTE

    def load(job):
        if label is None:
            raise ValueError("Simulated outage")
        return replay(now, label)

    tick(engine, lambda: now, "SIMULATION", load)
    with engine.connect() as c:
        return dict(
            one(
                c,
                """SELECT r.data->>'severity' severity,i.status,i.revision,t.id conversation,
            (SELECT count(*) FROM notifications) notices,(SELECT count(*) FROM outbox_events WHERE destination='SQS') events
            FROM farms f JOIN risk_assessments r ON r.id=f.current_assessment
            LEFT JOIN incidents i ON i.farm_id=f.id LEFT JOIN conversations t ON t.incident_id=i.id
            ORDER BY i.opened_at DESC LIMIT 1""",
            )
        )


def main():
    import argparse
    import json
    import secrets

    import uvicorn

    from .api import app_for
    from .demo import token

    parser = argparse.ArgumentParser(description="Isolated Phase 2 pilot replay")
    parser.add_argument(
        "--serve-step",
        type=int,
        choices=range(1, 7),
        help="Stop at this checkpoint and expose the local API on port 8001",
    )
    args = parser.parse_args()
    Path(".local").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=".local") as tmp, local_db(tmp) as url:
        engine = migrate(url)
        try:
            with engine.begin() as c:
                setup(c)
            report = []
            for minute, label in STEPS[: args.serve_step]:
                instant = (START + minute * MINUTE).isoformat()
                state = step(engine, minute, label)
                print(instant, state)
                with engine.connect() as c:
                    region = one(
                        c,
                        "SELECT data FROM regional_snapshots ORDER BY evaluated_at DESC LIMIT 1",
                    )["data"]
                    risk = one(
                        c,
                        "SELECT data FROM risk_assessments JOIN farms ON current_assessment=risk_assessments.id",
                    )["data"]
                    report.append(
                        dict(time=instant, regional=region, assessment=risk, **state)
                    )
            (OUTPUT / "phase2-report.json").write_text(
                json.dumps(report, indent=2, default=str)
            )
            if args.serve_step:
                # Keep the replay frozen while S3 inspects the real dashboard routes.
                key = secrets.token_bytes(32)
                (OUTPUT / "replay-tokens.json").write_text(
                    json.dumps({s: token(key, s) for s in ("A", "B")})
                )
                uvicorn.run(
                    app_for(engine, key), host="127.0.0.1", port=8001, access_log=False
                )
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
