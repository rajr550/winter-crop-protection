"""Explicit test-environment transport runner. The demo never imports this module."""

import argparse
import asyncio
import os
from contextlib import ExitStack

from sqlalchemy import create_engine

from .database import query
from .delivery import pump, push_sender, sqs_sender


def report(engine):
    with engine.connect() as c:
        return [
            dict(row)
            for row in query(
                c,
                """SELECT destination,state,count(*) AS rows,
            max(attempt) AS attempts,max(extract(epoch FROM now()-created_at))::int AS oldest_seconds
            FROM outbox_events GROUP BY destination,state ORDER BY destination,state""",
            ).mappings()
        ]


async def serve(engine, transports):
    stop = asyncio.Event()
    async with asyncio.TaskGroup() as group:
        for dest, send in transports.items():
            group.create_task(pump(engine, dest, send, stop))


def main():
    parser = argparse.ArgumentParser(description="S1 isolated integration database")
    parser.add_argument("--send", choices=["SQS", "PUSH", "both"])
    args = parser.parse_args()
    with ExitStack() as stack:
        engine = create_engine(
            os.environ["S1_TEST_DATABASE_URL"], pool_pre_ping=True, hide_parameters=True
        )
        stack.callback(engine.dispose)
        print(report(engine))
        if not args.send:
            return
        transports = {}
        if args.send in ("both", "SQS"):
            import boto3
            from botocore.config import Config

            client = boto3.client(
                "sqs",
                region_name=os.environ["AWS_REGION"],
                config=Config(
                    connect_timeout=4, read_timeout=8, retries={"total_max_attempts": 2}
                ),
            )
            stack.callback(client.close)
            transports["SQS"] = sqs_sender(client, os.environ["AGENT_QUEUE_URL"])
        if args.send in ("both", "PUSH"):
            transports["PUSH"] = push_sender(
                engine, os.environ["VAPID_PRIVATE_KEY"], os.environ["VAPID_SUBJECT"]
            )
        asyncio.run(serve(engine, transports))


if __name__ == "__main__":
    main()
