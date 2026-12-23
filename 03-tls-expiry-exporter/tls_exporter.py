"""Prometheus exporter for TLS certificate expiry and chain problems.

    python tls_exporter.py example.com:443 10.0.0.5:8443/api.internal --port 9219

A target is HOST:PORT, or HOST:PORT/NAME to send another server name (SNI) and check against it.

The handshake never stops at a bad certificate. The exporter reads the certificates, notes what
OpenSSL thinks is wrong with them, and still reports the expiry date.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import ipaddress
import select
import socket
import ssl
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from cryptography import x509
from OpenSSL import SSL
from OpenSSL.crypto import FILETYPE_ASN1, load_certificate
from prometheus_client import CollectorRegistry, start_http_server
from prometheus_client.core import GaugeMetricFamily

# OpenSSL verification codes: https://docs.openssl.org/3.5/man3/X509_STORE_CTX_get_error/
PROBLEMS = {
    9: "not_yet_valid",
    10: "expired",
    18: "self_signed",
    19: "untrusted_root",
    20: "missing_issuer",
    21: "missing_issuer",
}
REASONS = [*dict.fromkeys(PROBLEMS.values()), "name_mismatch", "other"]
FAILURES = ["dns", "refused", "timeout", "handshake", "network"]


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    name: str

    @classmethod
    def parse(cls, text: str) -> Target:
        address, _, name = text.partition("/")
        host, separator, port = address.rpartition(":")
        host = host.strip("[]")
        if not separator or not host or not port.isdecimal():
            raise argparse.ArgumentTypeError(f"expected HOST:PORT or HOST:PORT/NAME, got {text!r}")
        if not 0 < int(port) < 65536:
            raise argparse.ArgumentTypeError(f"bad port in {text!r}")
        try:
            host.encode("idna")
            name.encode("idna")
        except UnicodeError as error:
            raise argparse.ArgumentTypeError(f"bad host name in {text!r}: {error}") from error
        return cls(host, int(port), name or host)

    def __str__(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        address = f"{host}:{self.port}"
        return address if self.name == self.host else f"{address}/{self.name}"


@dataclass
class Result:
    target: Target
    failure: str | None = None  # one of FAILURES: no certificate was read
    leaf_expiry: float | None = None
    chain_expiry: float | None = None  # the earliest expiry among all certificates sent
    problems: set[str] = field(default_factory=set)
    seconds: float = 0.0


def make_context(ca_file: str | None = None) -> SSL.Context:
    context = SSL.Context(SSL.TLS_CLIENT_METHOD)
    if ca_file:
        context.load_verify_locations(ca_file)
        return context
    context.set_default_verify_paths()
    # OpenSSL cannot read the Windows certificate store, but the standard library can.
    for der in ssl.create_default_context().get_ca_certs(binary_form=True):
        with contextlib.suppress(SSL.Error, ValueError):
            context.get_cert_store().add_cert(load_certificate(FILETYPE_ASN1, der))
    return context


def is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def name_matches(cert: x509.Certificate, name: str) -> bool:
    """RFC 9525: compare with the SAN only; `*` stands for exactly one leftmost label."""
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (x509.ExtensionNotFound, x509.DuplicateExtension, ValueError):
        return False  # a SAN that is missing or cannot be read matches nothing
    if is_ip(name):
        return ipaddress.ip_address(name) in san.get_values_for_type(x509.IPAddress)
    name = name.encode("idna").decode().lower().rstrip(".")  # a SAN holds the ASCII form
    parent = name.partition(".")[2]
    for pattern in san.get_values_for_type(x509.DNSName):
        pattern = pattern.lower()
        if pattern == name or (parent and pattern == f"*.{parent}"):
            return True
    return False


def connect(target: Target, deadline: float) -> socket.socket:
    """Try each address in turn. They share one deadline, so dead addresses cannot add up."""
    error: OSError = TimeoutError()
    for family, kind, protocol, _, address in socket.getaddrinfo(
        target.host, target.port, type=socket.SOCK_STREAM
    ):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        sock = socket.socket(family, kind, protocol)
        sock.settimeout(remaining)
        try:
            sock.connect(address)
            return sock
        except OSError as failed:
            sock.close()
            error = failed
    raise error


def handshake(connection: SSL.Connection, sock: socket.socket, deadline: float) -> None:
    """Complete the handshake before `deadline`, however slowly the server sends its bytes."""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        try:
            connection.do_handshake()
            return
        except SSL.WantReadError:
            select.select([sock], [], [], remaining)
        except SSL.WantWriteError:
            select.select([], [sock], [], remaining)


def read_certificates(
    target: Target, timeout: float, context: SSL.Context
) -> tuple[list[x509.Certificate], set[str]]:
    """Return the certificates the server sent, leaf first, and OpenSSL's complaints."""
    problems: set[str] = set()

    def note(_connection, _cert, code: int, _depth: int, ok: int) -> bool:
        if not ok:
            problems.add(PROBLEMS.get(code, "other"))
        return True  # continue, because the expiry of a bad certificate is still wanted

    deadline = time.monotonic() + timeout
    with connect(target, deadline) as sock:
        sock.setblocking(False)
        connection = SSL.Connection(context, sock)
        connection.set_verify(SSL.VERIFY_PEER, note)
        if not is_ip(target.name):  # RFC 6066 does not allow IP addresses in SNI
            connection.set_tlsext_host_name(target.name.encode("idna"))
        connection.set_connect_state()
        try:
            handshake(connection, sock, deadline)
        except SSL.Error as error:
            # A server that wants a client certificate sends its own before it rejects the probe.
            if "alert" not in str(error) or not connection.get_peer_cert_chain():
                raise
        return connection.get_peer_cert_chain(as_cryptography=True) or [], problems


def probe(target: Target, context: SSL.Context, timeout: float = 5.0) -> Result:
    result = Result(target)
    started = time.monotonic()
    try:
        chain, result.problems = read_certificates(target, timeout, context)
        expiries = [cert.not_valid_after_utc.timestamp() for cert in chain]
        result.leaf_expiry, result.chain_expiry = expiries[0], min(expiries)
        if not name_matches(chain[0], target.name):
            result.problems.add("name_mismatch")
    except socket.gaierror:
        result.failure = "dns"
    except ConnectionRefusedError:
        result.failure = "refused"
    except TimeoutError:
        result.failure = "timeout"
    except (SSL.Error, IndexError):
        result.failure = "handshake"
    except OSError:
        result.failure = "network"
    result.seconds = time.monotonic() - started
    return result


class TLSCollector:
    """Probes every target on each scrape, in parallel."""

    def __init__(self, targets: list[Target], context: SSL.Context, timeout: float) -> None:
        self.targets, self.context, self.timeout = targets, context, timeout

    def collect(self) -> Iterator[GaugeMetricFamily]:
        def gauge(name: str, text: str, *labels: str) -> GaugeMetricFamily:
            return GaugeMetricFamily(name, text, labels=["target", *labels])

        read = gauge("tls_certificate_read", "1 if the server sent a certificate")
        failed = gauge("tls_probe_failure", "1 for the reason no certificate was read", "reason")
        expiry = gauge(
            "tls_certificate_not_after_seconds",
            "Expiry as a Unix time: the leaf, and the earliest certificate in the chain",
            "scope",
        )
        problem = gauge("tls_chain_problem", "1 if this problem was found", "problem")
        seconds = gauge("tls_probe_duration_seconds", "Time the probe took")

        with ThreadPoolExecutor(max_workers=min(32, len(self.targets) or 1)) as pool:
            results = pool.map(lambda t: probe(t, self.context, self.timeout), self.targets)
        for result in results:
            target = str(result.target)
            read.add_metric([target], result.failure is None)
            seconds.add_metric([target], result.seconds)
            for reason in FAILURES:
                failed.add_metric([target, reason], result.failure == reason)
            if result.failure is None:
                expiry.add_metric([target, "leaf"], result.leaf_expiry)
                expiry.add_metric([target, "chain"], result.chain_expiry)
                for reason in REASONS:
                    problem.add_metric([target, reason], reason in result.problems)
        yield from (read, failed, expiry, problem, seconds)


def describe(result: Result) -> str:
    if result.failure:
        return f"no certificate: {result.failure}"
    now = datetime.datetime.now(datetime.UTC).timestamp()
    leaf, chain = ((t - now) / 86400 for t in (result.leaf_expiry, result.chain_expiry))
    text = f"leaf {leaf:+.1f} days, chain {chain:+.1f} days"
    return f"{text}, problems: {', '.join(sorted(result.problems)) or 'none'}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("targets", nargs="+", type=Target.parse, metavar="HOST:PORT[/NAME]")
    parser.add_argument("--port", type=int, default=9219)
    parser.add_argument("--timeout", type=float, default=5.0, help="seconds per target, in total")
    parser.add_argument("--ca-file", help="trust only the CAs in this PEM file")
    parser.add_argument("--once", action="store_true", help="print the results and exit")
    args = parser.parse_args()
    try:
        context = make_context(args.ca_file)
    except SSL.Error:
        parser.error(f"cannot read CA certificates from {args.ca_file}")
    if args.once:
        results = [probe(target, context, args.timeout) for target in args.targets]
        for result in results:
            print(f"{result.target}  {describe(result)}")
        return 1 if any(result.failure or result.problems for result in results) else 0
    registry = CollectorRegistry()
    registry.register(TLSCollector(args.targets, context, args.timeout))
    server, thread = start_http_server(args.port, registry=registry)
    print(f"listening on :{args.port}/metrics", flush=True)
    try:
        thread.join()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
