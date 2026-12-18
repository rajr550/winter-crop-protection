"""Loopback TLS for local integration only. No persistent credentials or trust-store edits."""
import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import uvicorn

from .api import create_app, ROUTES
from .smoke import example, headers


def certificate(folder):
    now = datetime.now(timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    san = x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                       x509.IPAddress(ipaddress.ip_address("127.0.0.1"))])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1))
            .add_extension(san, critical=False).sign(key, hashes.SHA256()))
    pem, private = Path(folder)/"localhost.pem", Path(folder)/"localhost.key"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                          serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    return str(pem), str(private)


def check(server, sock, url, pem, key):
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        if not server.started:
            raise RuntimeError("Local HTTPS startup failed")
        with httpx.Client(base_url=url, verify=ssl.create_default_context(cafile=pem),
                          trust_env=False) as client:
            for path, mode in ROUTES.items():
                body = example(datetime.now(timezone.utc))
                body["mode"] = mode
                response = client.post(path, json=body, headers=headers(body, path, key))
                response.raise_for_status()
                tasks = response.json()["data"]["tasks"]
                if len(tasks) != 2:
                    raise ValueError("Expected two synthetic tasks")
                print(path, response.status_code, len(tasks), "synthetic tasks")
    finally:
        server.should_exit = True
        thread.join(10)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Run isolated synthetic HTTPS checks and exit")
    args = parser.parse_args()
    key = secrets.token_urlsafe(32) if args.check else os.environ["ADVISOR_SIGNING_KEY"]
    app = create_app(key, simulation=args.check)
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(dir=root, prefix=".advisor-tls-") as folder, socket.socket() as sock:
        pem, private = certificate(folder)
        sock.bind(("127.0.0.1", 0 if args.check else 8443))
        url = f"https://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, ssl_certfile=pem, ssl_keyfile=private,
                                               access_log=False, log_level="warning"))
        if args.check:
            check(server, sock, url, pem, key)
        else:
            print(f"$env:ADVISOR_URL = '{url}'\n$env:SSL_CERT_FILE = '{pem}'", flush=True)
            server.run(sockets=[sock])


if __name__ == "__main__":
    main()
