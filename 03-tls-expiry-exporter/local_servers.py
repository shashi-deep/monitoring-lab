"""Local TLS servers with generated certificates, one for each situation to test."""

from __future__ import annotations

import contextlib
import datetime
import ipaddress
import socket
import ssl
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

NOW = datetime.datetime.now(datetime.UTC)


@dataclass
class Identity:
    cert: x509.Certificate
    key: ec.EllipticCurvePrivateKey

    def pem(self) -> bytes:
        return self.cert.public_bytes(serialization.Encoding.PEM)

    def key_pem(self) -> bytes:
        return self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )


def issue(
    name: str,
    issuer: Identity | None = None,
    days: float = 90,
    starts: float = -30,
    ca: bool = False,
) -> Identity:
    """Create a certificate that expires in `days`. Without an issuer it signs itself."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    signer = issuer.key if issuer else key
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer.cert.subject if issuer else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW + datetime.timedelta(days=min(starts, days - 1)))
        .not_valid_after(NOW + datetime.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False
        )
    )
    if not ca:
        try:
            entry: x509.GeneralName = x509.IPAddress(ipaddress.ip_address(name))
        except ValueError:
            entry = x509.DNSName(name)
        builder = builder.add_extension(x509.SubjectAlternativeName([entry]), critical=False)
    return Identity(builder.sign(signer, hashes.SHA256()), key)


def serve(handler: Callable[[socket.socket], None], stop: threading.Event) -> int:
    """Accept connections on a free port and give each one to `handler` in a thread."""
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(0.2)

    def handle(client: socket.socket) -> None:
        with client, contextlib.suppress(OSError):
            client.settimeout(5)
            handler(client)

    def loop() -> None:
        with listener:
            while not stop.is_set():
                with contextlib.suppress(TimeoutError):
                    client, _ = listener.accept()
                    threading.Thread(target=handle, args=(client,), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return listener.getsockname()[1]


@contextlib.contextmanager
def lab() -> Iterator[tuple[dict[str, int], str]]:
    """Yield {situation: port} and the path of the root CA file."""
    root = issue("Lab Root", days=3650, ca=True)
    middle = issue("Lab Intermediate", root, days=1000, ca=True)
    old_middle = issue("Lab Old Intermediate", root, days=6, ca=True)
    private_root = issue("Private Root", days=3650, ca=True)
    host = "shop.test"
    chains = {
        "healthy": [issue(host, middle), middle],
        "expires in 5 days": [issue(host, middle, days=5), middle],
        "expired": [issue(host, middle, days=-3), middle],
        "not valid yet": [issue(host, middle, starts=2), middle],
        "self-signed": [issue(host)],
        "unknown root": [issue(host, private_root), private_root],
        "intermediate not sent": [issue(host, middle)],
        "intermediate expires first": [issue(host, old_middle), old_middle],
        "wrong name": [issue("other.test", middle), middle],
    }
    stop = threading.Event()
    with tempfile.TemporaryDirectory() as tmp:

        def tls_context(chain: list[Identity]) -> ssl.SSLContext:
            path = Path(tmp, "server.pem")
            path.write_bytes(chain[0].key_pem() + b"".join(item.pem() for item in chain))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(path)
            return context

        def tls_server(context: ssl.SSLContext) -> int:
            def handler(client: socket.socket) -> None:
                with context.wrap_socket(client, server_side=True) as secure:
                    secure.recv(1)

            return serve(handler, stop)

        ports = {name: tls_server(tls_context(chain)) for name, chain in chains.items()}

        # One address, two sites. The default certificate expires long after the one for api.test.
        by_name = tls_context([issue("default.test", middle, days=80), middle])
        api = tls_context([issue("api.test", middle, days=4), middle])

        def choose(sock: ssl.SSLSocket, name: str | None, _context: ssl.SSLContext) -> None:
            if name == "api.test":
                sock.context = api

        by_name.sni_callback = choose
        ports["two sites"] = tls_server(by_name)

        ca_file = Path(tmp, "root.pem")
        ca_file.write_bytes(root.pem())
        mutual = tls_context([issue(host, middle, days=9), middle])
        mutual.maximum_version = ssl.TLSVersion.TLSv1_2
        mutual.verify_mode = ssl.CERT_REQUIRED
        mutual.load_verify_locations(ca_file)
        ports["wants a client cert"] = tls_server(mutual)

        def silent(client: socket.socket) -> None:
            stop.wait(5)

        def drip(client: socket.socket) -> None:
            """Announce a long TLS record, then send one byte every 0.2 seconds."""
            client.sendall(b"\x16\x03\x03\x10\x00")
            for _ in range(50):
                time.sleep(0.2)
                client.sendall(b"\x02")

        ports["never answers"] = serve(silent, stop)
        ports["answers very slowly"] = serve(drip, stop)
        ports["not TLS"] = serve(lambda client: client.sendall(b"HTTP/1.1 400\r\n\r\n"), stop)

        try:
            yield ports, str(ca_file)
        finally:
            stop.set()
