# 03 TLS expiry exporter

A Prometheus exporter for certificate expiry that also works when the certificate is bad. A normal TLS client
refuses such a certificate, so a script built on one loses the expiry date at the moment the certificate expires.
The metric disappears, and an alert such as `expiry - time() < 14 days` goes quiet. This exporter completes the
handshake and reports both the date and the problem.

## Run it

```
uv run python 03-tls-expiry-exporter/demo.py       # local servers with generated certificates
uv run python 03-tls-expiry-exporter/tls_exporter.py --once github.com:443
uv run python 03-tls-expiry-exporter/tls_exporter.py github.com:443 10.0.0.5:8443/api.internal
uv run pytest 03-tls-expiry-exporter
```

The third command serves metrics on port 9219. A target is `HOST:PORT`, or `HOST:PORT/NAME` to ask for another
server name (SNI). The demo compares the exporter with a short script that verifies the certificate and reads
`notAfter`:

```
server                      usual check      exporter
healthy                     +90.0 days       leaf +90.0 days, chain +90.0 days, problems: none
expires in 5 days           +5.0 days        leaf +5.0 days, chain +5.0 days, problems: none
expired                     none: rejected   leaf -3.0 days, chain -3.0 days, problems: expired
not valid yet               none: rejected   leaf +90.0 days, chain +90.0 days, problems: not_yet_valid
self-signed                 none: rejected   leaf +90.0 days, chain +90.0 days, problems: self_signed
unknown root                none: rejected   leaf +90.0 days, chain +90.0 days, problems: untrusted_root
intermediate not sent       none: rejected   leaf +90.0 days, chain +90.0 days, problems: missing_issuer
intermediate expires first  +90.0 days       leaf +90.0 days, chain +6.0 days, problems: none
wrong name                  none: rejected   leaf +90.0 days, chain +90.0 days, problems: name_mismatch
two sites                   +4.0 days        leaf +4.0 days, chain +4.0 days, problems: none
wants a client cert         none: failed     leaf +9.0 days, chain +9.0 days, problems: none
never answers               none: timeout    no certificate: timeout
answers very slowly         none: timeout    no certificate: timeout
not TLS                     none: failed     no certificate: handshake
```

The usual check gives a date for 4 of the 14 servers. The exporter gives one for all 11 that send a certificate.
In the `intermediate expires first` row both read the leaf, but only the exporter shows that the chain breaks in
6 days.

## Metrics

| Metric | Meaning |
| --- | --- |
| `tls_certificate_not_after_seconds{scope="leaf"\|"chain"}` | Expiry of the server certificate, and the earliest in the chain |
| `tls_chain_problem{problem}` | 1 for each problem found |
| `tls_certificate_read` | 0 if no certificate was read |
| `tls_probe_failure{reason}` | Why: `dns`, `refused`, `timeout`, `handshake` or `network` |
| `tls_probe_duration_seconds` | Time taken |

Alerts that cover them are `tls_certificate_not_after_seconds - time() < 14 * 86400`, `tls_chain_problem == 1` and
`tls_certificate_read == 0`.

## How it works

- pyOpenSSL calls a function for every verification error. Here that function records the error and lets the
  handshake continue. No data is sent over the connection afterwards.
- The whole probe has one deadline (5 seconds by default), shared by all addresses of a host and by the
  handshake, so a server that sends one byte at a time cannot hold it open.
- Targets are probed in parallel on each scrape, 32 at a time. Keep `--timeout` below the scrape timeout.
- Some servers want a client certificate and reject the probe. They have already sent their own, so it is still
  read.

## Limits

- `missing_issuer` means that the next certificate was neither sent nor trusted. It can be the server's mistake or
  a private CA. Pass `--ca-file` for a private CA.
- On Windows the exporter sees only the root CAs already in the Windows store. In one check on Windows,
  `example.com` was reported as `missing_issuer` until a full CA file was passed.
- An expired extra certificate in the chain counts towards `scope="chain"`, even if clients can use another path.
- DNS lookups are not covered by the deadline. Revocation (OCSP, CRL) and STARTTLS are not supported.

## Prior art

[blackbox_exporter](https://github.com/prometheus/blackbox_exporter) is the usual choice and has expiry metrics.
Its TCP probe
[returns before setting them](https://github.com/prometheus/blackbox_exporter/blob/master/prober/tcp.go) if
verification fails, unless `insecure_skip_verify` is set, and then it does not verify.
[ssl_exporter](https://github.com/ribbybibby/ssl_exporter) and
[x509-certificate-exporter](https://github.com/enix/x509-certificate-exporter) are more complete tools. Name
matching follows [RFC 9525](https://www.rfc-editor.org/rfc/rfc9525).
