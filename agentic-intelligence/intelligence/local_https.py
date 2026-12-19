"""Loopback TLS for local integration only. No persistent credentials or trust-store edits."""
import argparse
from contextlib import contextmanager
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
    # Trust only this ephemeral root, never a machine-wide test certificate.
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Integration test CA")])
    root = (x509.CertificateBuilder().subject_name(issuer).issuer_name(issuer)
            .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False), True)
            .sign(ca_key, hashes.SHA256()))
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1))
            .add_extension(san, critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(ca_key, hashes.SHA256()))
    pem, private = Path(folder)/"localhost.pem", Path(folder)/"localhost.key"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                          serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    trust = Path(folder)/"ca.pem"
    trust.write_bytes(root.public_bytes(serialization.Encoding.PEM))
    return str(pem), str(private), str(trust)


@contextmanager
def running_client(server, sock, url, pem):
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
            yield client
    finally:
        server.should_exit = True
        thread.join(10)


@contextmanager
def local_server(key, *, simulation):
    app = create_app(key, simulation=simulation)
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(dir=root, prefix=".advisor-tls-") as folder, socket.socket() as sock:
        pem, private, trust = certificate(folder)
        sock.bind(("127.0.0.1", 0 if simulation else 8443))
        url = f"https://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, ssl_certfile=pem, ssl_keyfile=private,
                                               access_log=False, log_level="warning", ws="none"))
        yield server, sock, url, trust


@contextmanager
def simulation_client(*, clock=None, tcp=False):
    """Use isolated, verified TLS and a new key for each simulation."""
    key = secrets.token_urlsafe(32)
    if tcp:
        if clock:
            raise ValueError("TCP smoke uses wall time")
        with local_server(key, simulation=True) as args, running_client(*args) as client:
            yield client, key
        return
    from .local_tls import verified_client
    with verified_client(create_app(key, simulation=True, clock=clock)) as (client, _):
        yield client, key


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Run synthetic HTTPS checks and exit")
    args = parser.parse_args()
    if args.check:
        with simulation_client(tcp=True) as (client, key):
            for path, mode in ROUTES.items():
                body = example(datetime.now(timezone.utc))
                body["mode"] = mode
                response = client.post(path, json=body, headers=headers(body, path, key))
                response.raise_for_status()
                tasks = response.json()["data"]["tasks"]
                if len(tasks) != 2:
                    raise ValueError("Expected two synthetic tasks")
                print(path, response.status_code, len(tasks), "synthetic tasks")
    else:
        with local_server(os.environ["ADVISOR_SIGNING_KEY"], simulation=False) as (server, sock, url, pem):
            print(f"$env:ADVISOR_URL = '{url}'\n$env:SSL_CERT_FILE = '{pem}'", flush=True)
            server.run(sockets=[sock])


if __name__ == "__main__":
    main()
