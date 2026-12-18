"""Run all tests against a disposable loopback PostgreSQL cluster, never a user's database."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    with tempfile.TemporaryDirectory(prefix="m2-pg-") as tmp:
        p = Path(tmp)
        binary = Path(os.environ.get("PG_BIN", r"C:\Program Files\PostgreSQL\18\bin"))
        password = secrets.token_hex(20)
        (p / "password").write_text(password + "\n")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        def pg(name, *args):
            subprocess.run(
                [str(binary / name), "-D", str(p / "data"), *args],
                check=True,
                stdout=subprocess.DEVNULL,
            )

        pg(
            "initdb",
            "-U",
            "m2",
            "--auth=scram-sha-256",
            "--pwfile",
            str(p / "password"),
            "--no-sync",
            "--no-locale",
            "--encoding=UTF8",
        )
        try:
            pg("pg_ctl", "-l", str(p / "log"), "-w", "-o", f"-h 127.0.0.1 -p {port}", "start")
        except subprocess.CalledProcessError:
            if (p / "log").exists():
                print((p / "log").read_text(errors="replace")[-600:])
            raise
        try:
            os.environ["TEST_DATABASE_URL"] = (
                f"postgresql://m2:{password}@127.0.0.1:{port}/postgres"
            )
            return subprocess.call([sys.executable, "-X", "utf8", "-m", "unittest", "-q"])
        finally:
            pg("pg_ctl", "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    sys.exit(main())
