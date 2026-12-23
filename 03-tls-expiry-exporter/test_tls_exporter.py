import argparse
import socket
import time

import local_servers
import pytest
import tls_exporter
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import ExtensionOID
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.parser import text_string_to_metric_families
from tls_exporter import Target, TLSCollector, make_context, probe

DAY = 86400


@pytest.fixture(scope="module")
def servers():
    with local_servers.lab() as (ports, ca_file):
        yield ports, make_context(ca_file)


def check(servers, situation, name="shop.test"):
    ports, context = servers
    return probe(Target("127.0.0.1", ports[situation], name), context, timeout=1)


def days(expiry):
    return round((expiry - time.time()) / DAY)


@pytest.mark.parametrize(
    ("situation", "leaf", "chain", "problems"),
    [
        ("healthy", 90, 90, set()),
        ("expires in 5 days", 5, 5, set()),
        ("expired", -3, -3, {"expired"}),
        ("not valid yet", 90, 90, {"not_yet_valid"}),
        ("self-signed", 90, 90, {"self_signed"}),
        ("unknown root", 90, 90, {"untrusted_root"}),
        ("intermediate not sent", 90, 90, {"missing_issuer"}),
        ("intermediate expires first", 90, 6, set()),
        ("wrong name", 90, 90, {"name_mismatch"}),
        ("wants a client cert", 9, 9, set()),
    ],
)
def test_certificate_is_read_and_problems_are_named(servers, situation, leaf, chain, problems):
    result = check(servers, situation)
    assert result.failure is None
    assert (days(result.leaf_expiry), days(result.chain_expiry)) == (leaf, chain)
    assert result.problems == problems


def test_server_name_selects_the_certificate(servers):
    assert days(check(servers, "two sites", "api.test").leaf_expiry) == 4
    wrong = check(servers, "two sites", "unknown.test")
    assert days(wrong.leaf_expiry) == 80
    assert wrong.problems == {"name_mismatch"}


@pytest.mark.parametrize("situation", ["never answers", "answers very slowly"])
def test_slow_servers_cannot_hold_the_scrape(servers, situation):
    started = time.monotonic()
    assert check(servers, situation).failure == "timeout"
    assert time.monotonic() - started < 2


def test_connection_failures_are_named(servers):
    _, context = servers
    assert check(servers, "not TLS").failure == "handshake"
    assert probe(Target("name.invalid", 443, "name.invalid"), context, 5).failure == "dns"


def test_nothing_listening(servers):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
    _, context = servers
    assert probe(Target("127.0.0.1", port, "shop.test"), context, 5).failure == "refused"


def test_metrics_keep_the_expiry_of_an_expired_certificate(servers):
    ports, context = servers
    targets = [Target("127.0.0.1", ports[name], "shop.test") for name in ("expired", "not TLS")]
    registry = CollectorRegistry()
    registry.register(TLSCollector(targets, context, timeout=1))
    page = generate_latest(registry).decode()
    samples = {
        (sample.name, sample.labels["target"], *sorted(set(sample.labels.values()) - {target})): (
            sample.value
        )
        for family in text_string_to_metric_families(page)
        for sample in family.samples
        for target in [sample.labels["target"]]
    }
    expired, broken = map(str, targets)
    assert days(samples["tls_certificate_not_after_seconds", expired, "leaf"]) == -3
    assert samples["tls_chain_problem", expired, "expired"] == 1
    assert samples["tls_chain_problem", expired, "self_signed"] == 0
    assert samples["tls_certificate_read", broken] == 0
    assert samples["tls_probe_failure", broken, "handshake"] == 1
    assert ("tls_certificate_not_after_seconds", broken, "leaf") not in samples


def test_one_slow_target_does_not_delay_the_others(servers):
    ports, context = servers
    slow = [Target("127.0.0.1", ports["never answers"], f"s{i}.test") for i in range(8)]
    registry = CollectorRegistry()
    registry.register(TLSCollector(slow, context, timeout=1))
    started = time.monotonic()
    generate_latest(registry)
    assert time.monotonic() - started < 3


@pytest.mark.parametrize(
    ("pattern", "name", "expected"),
    [
        ("*.shop.test", "a.shop.test", True),
        ("*.shop.test", "shop.test", False),
        ("*.shop.test", "a.b.shop.test", False),
        ("Shop.Test", "shop.test", True),
        ("10.0.0.1", "10.0.0.1", True),
        ("10.0.0.1", "10.0.0.2", False),
        ("xn--bcher-kva.test", "b\u00fccher.test", True),
    ],
)
def test_name_matching(pattern, name, expected):
    cert = local_servers.issue(pattern).cert
    assert tls_exporter.name_matches(cert, name) is expected


def test_an_unreadable_san_is_a_mismatch_and_not_a_crash():
    """An exception here would fail the whole scrape, for every target."""
    good = local_servers.issue("shop.test")
    garbage = x509.UnrecognizedExtension(ExtensionOID.SUBJECT_ALTERNATIVE_NAME, b"\x30\x05junk")
    cert = (
        x509.CertificateBuilder()
        .subject_name(good.cert.subject)
        .issuer_name(good.cert.subject)
        .public_key(good.key.public_key())
        .serial_number(1)
        .not_valid_before(good.cert.not_valid_before_utc)
        .not_valid_after(good.cert.not_valid_after_utc)
        .add_extension(garbage, critical=False)
        .sign(good.key, hashes.SHA256())
    )
    assert tls_exporter.name_matches(cert, "shop.test") is False


def test_target_syntax():
    assert Target.parse("shop.test:443") == Target("shop.test", 443, "shop.test")
    assert Target.parse("[::1]:8443/api.test") == Target("::1", 8443, "api.test")
    assert str(Target.parse("[::1]:8443/api.test")) == "[::1]:8443/api.test"
    long = "a" * 70 + ".test"
    bad_targets = ["shop.test", "shop.test:https", ":443", "shop.test:0", "shop.test:99999"]
    for bad in [*bad_targets, f"{long}:443", f"{long}:443/shop.test", f"shop.test:443/{long}"]:
        with pytest.raises(argparse.ArgumentTypeError):
            Target.parse(bad)
