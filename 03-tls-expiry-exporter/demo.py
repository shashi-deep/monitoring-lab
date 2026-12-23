"""Probe each local server twice: with a normal verifying client, and with the exporter."""

import datetime
import socket
import ssl

import local_servers
from tls_exporter import Target, describe, make_context, probe


def usual_check(port: int, name: str, ca_file: str) -> str:
    """A common short script: connect, verify, read notAfter."""
    context = ssl.create_default_context(cafile=ca_file)
    try:
        with socket.create_connection(("127.0.0.1", port), 1) as raw:
            with context.wrap_socket(raw, server_hostname=name) as sock:
                expiry = ssl.cert_time_to_seconds(sock.getpeercert()["notAfter"])
    except ssl.SSLCertVerificationError:
        return "none: rejected"
    except (TimeoutError, ssl.SSLWantReadError):  # Python raises either when time runs out
        return "none: timeout"
    except OSError:
        return "none: failed"
    now = datetime.datetime.now(datetime.UTC).timestamp()
    return f"{(expiry - now) / 86400:+.1f} days"


with local_servers.lab() as (ports, ca_file):
    trusted = make_context(ca_file)
    print(f"{'server':<27} {'usual check':<16} exporter")
    for situation, port in ports.items():
        name = "api.test" if situation == "two sites" else "shop.test"
        result = probe(Target("127.0.0.1", port, name), trusted, timeout=1)
        print(f"{situation:<27} {usual_check(port, name, ca_file):<16} {describe(result)}")
