"""In-process HTTPS for isolated simulations on hosts that intercept loopback TLS.

Use real OpenSSL endpoints and HTTP/1.1 framing. Only the socket is replaced
by memory BIOs. No global trust changes and no automatic retry in plaintext.
"""

import ssl
from contextlib import contextmanager
from tempfile import TemporaryDirectory

import h11
import httpx
from fastapi.testclient import TestClient


def handshake(server, trust, hostname):
    peers = []
    for context, serving in [(ssl.create_default_context(cafile=trust), False), (server, True)]:
        incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        tls = context.wrap_bio(
            incoming, outgoing, server_side=serving, server_hostname=None if serving else hostname
        )
        peers.append((tls, incoming, outgoing))
    done = set()
    for _ in range(16):
        for i, (tls, _, outgoing) in enumerate(peers):
            if i not in done:
                try:
                    tls.do_handshake()
                    done.add(i)
                except ssl.SSLWantReadError:
                    pass
            if outgoing.pending:
                peers[1 - i][1].write(outgoing.read())
        if len(done) == 2:
            return peers
    raise ssl.SSLError("Incomplete local TLS handshake")


def exchange(sender, receiver, writer, reader, head, body):
    packet = writer.send(head) + writer.send(h11.Data(data=body)) + writer.send(h11.EndOfMessage())
    sender[0].write(packet)
    receiver[1].write(sender[2].read())
    message = None
    decoded = bytearray()
    while True:
        event = reader.next_event()
        if event is h11.NEED_DATA:
            reader.receive_data(receiver[0].read(16384))
        elif isinstance(event, h11.Data):
            decoded.extend(event.data)
        elif isinstance(event, h11.EndOfMessage):
            return message, bytes(decoded)
        elif isinstance(event, (h11.Request, h11.Response)):
            message = event
        else:
            raise httpx.ProtocolError("Unexpected HTTP framing")


class LocalTLS(httpx.BaseTransport):
    def __init__(self, app, pem, private, trust):
        self.server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.server.load_cert_chain(pem, private)
        self.app, self.trust = app, trust

    def handle_request(self, request):
        if request.url.scheme != "https":
            raise ValueError("HTTPS only")
        client, server = handshake(self.server, self.trust, request.url.host)
        a, b = h11.Connection(h11.CLIENT), h11.Connection(h11.SERVER)
        head, body = exchange(
            client,
            server,
            a,
            b,
            h11.Request(
                method=request.method, target=request.url.raw_path, headers=request.headers.raw
            ),
            request.read(),
        )
        reply = self.app.request(
            head.method.decode(),
            head.target.decode(),
            headers=list(head.headers),
            content=body,
            follow_redirects=False,
        )
        # TestClient already decompresses responses.
        headers = httpx.Headers(reply.headers)
        for name in ("content-encoding", "transfer-encoding"):
            headers.pop(name, None)
        headers["content-length"] = str(len(reply.content))
        status, data = exchange(
            server,
            client,
            b,
            a,
            h11.Response(status_code=reply.status_code, headers=headers.raw),
            reply.content,
        )
        return httpx.Response(status.status_code, headers=list(status.headers), content=data)


@contextmanager
def verified_client(app):
    from .local_https import certificate

    url = "https://localhost"
    with TemporaryDirectory(dir=".") as folder, TestClient(app, base_url=url) as gateway:
        transport = LocalTLS(gateway, *certificate(folder))
        with httpx.Client(base_url=url, transport=transport, trust_env=False) as client:
            yield client, gateway
