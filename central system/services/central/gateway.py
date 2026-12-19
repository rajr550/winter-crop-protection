"""Single gateway for the pilot. Thread workers send back to the owning event loop."""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from .database import one, query
from .delivery import pump
from .incidents import reminders


class Gateway:
    def __init__(self, engine, clock, channels):
        self.engine = engine
        self.clock = clock
        self.channels = channels
        self.live = {}

    async def broadcast(self, owner, frame):
        async def send(ws):
            try:
                await asyncio.wait_for(ws.send_json(frame), 2)
                return 0
            except Exception:
                try:
                    await asyncio.wait_for(ws.close(code=1013), 0.25)
                except Exception:
                    pass
                return 1

        targets = [
            ws
            for farmer, ws, end in list(self.live.values())
            if farmer == owner and end > time.time()
        ]
        failures = await asyncio.gather(*(send(ws) for ws in targets))
        return dict(attempted=len(targets), failed=sum(failures))

    def forward(self, row):
        body = row["body"]
        with self.engine.connect() as c:
            valid = one(
                c,
                """SELECT i.revision,p.version FROM incidents i JOIN farms f ON f.id=i.farm_id
                LEFT JOIN protection_plans p ON p.incident_id=i.id AND p.version=(SELECT max(version) FROM protection_plans WHERE incident_id=i.id)
                WHERE i.id=:i AND f.farmer_id=:o AND i.reason IS DISTINCT FROM 'CONSENT_WITHDRAWN'""",
                i=body["incident_id"],
                o=row["farmer_id"],
            )
            if not valid or any(
                k in body and valid[k] != body[k] for k in ("revision", "version")
            ):
                return "SKIPPED"
        future = asyncio.run_coroutine_threadsafe(
            self.broadcast(row["farmer_id"], body), self.loop
        )
        counts = future.result(timeout=5)
        return "SENT" if counts["attempted"] else "SKIPPED"

    @asynccontextmanager
    async def lifespan(self, app):
        self.loop = asyncio.get_running_loop()
        stop = asyncio.Event()
        jobs = []
        # The deterministic pilot also owns a single registry after a restore.
        if self.channels is not None or self.engine.get_execution_options().get(
            "grounded_pilot"
        ):
            with self.engine.begin() as c:
                # This server owns the single pilot connection registry.
                query(c, "DELETE FROM websocket_connections")

        if self.channels is not None:

            async def due():
                while not stop.is_set():
                    try:
                        await asyncio.to_thread(reminders, self.engine, self.clock())
                    except Exception as exc:
                        logging.warning("Reminder check failed: %s", type(exc).__name__)
                    try:
                        await asyncio.wait_for(stop.wait(), 1)
                    except TimeoutError:
                        pass

            jobs.append(asyncio.create_task(due()))
            for dest, send in {**self.channels, "SOCKET": self.forward}.items():
                jobs.append(
                    asyncio.create_task(
                        pump(self.engine, dest, send, stop, send == record)
                    )
                )
        try:
            yield
        finally:
            stop.set()
            await asyncio.gather(*jobs)


def record(row):
    # Keep subscriptions, tokens, and raw chat outside the local transport log.
    with Path(".local/phase3-deliveries.jsonl").open("a", encoding="utf8") as f:
        f.write(
            json.dumps(
                dict(
                    delivery_id=str(row["delivery_id"]),
                    destination=row["destination"],
                    body=row["body"],
                )
            )
            + "\n"
        )
