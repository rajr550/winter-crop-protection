"""Local pilot database and short transaction helpers."""

import secrets
import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg.types.json import Jsonb
from sqlalchemy import create_engine, text


@contextmanager
def local_db(folder):
    # Use bundled binaries directly to require password auth even on loopback.
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    data = folder / "data"
    password = folder / "password"
    binaries = Path(sys.prefix) / "Lib/site-packages/pgserver/pginstall/bin"

    def run(name, *args):
        subprocess.run(
            [binaries / (name + ".exe"), "-D", data, *args],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    if not data.exists():
        password.write_text(secrets.token_hex(32))
        run(
            "initdb",
            "-U",
            "postgres",
            "-A",
            "scram-sha-256",
            "--pwfile",
            password,
            "-E",
            "UTF8",
            "--locale=C",
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    run(
        "pg_ctl",
        "-l",
        folder / "postgres.log",
        "-o",
        f"-h 127.0.0.1 -p {port}",
        "-w",
        "start",
    )
    try:
        yield f"postgresql+psycopg://postgres:{password.read_text()}@127.0.0.1:{port}/postgres"
    finally:
        run("pg_ctl", "-m", "fast", "-w", "stop")


def migrate(url):
    engine = create_engine(url, pool_pre_ping=True)
    cfg = Config("alembic.ini")
    with engine.begin() as c:
        cfg.attributes["connection"] = c
        command.upgrade(cfg, "head")
    return engine


def query(c, sql, **args):
    return c.execute(
        text(sql),
        {k: Jsonb(v) if isinstance(v, (dict, list)) else v for k, v in args.items()},
    )


def one(c, sql, **args):
    return query(c, sql, **args).mappings().first()
