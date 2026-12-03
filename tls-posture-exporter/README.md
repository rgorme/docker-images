# tls-posture-exporter

Blackbox-style Prometheus exporter that reports what a TLS server accepts:
whether it requires TLS 1.3, and whether it supports or requires post-quantum
(ML-KEM hybrid) key exchange. It only does TLS handshakes and never sends an
HTTP request, so login redirects in front of a site do not matter.

`GET /probe?target=<host[:port] or URL>&module=<module>` runs four handshakes:

| Handshake | Client offers |
|---|---|
| default | what a current Go client offers (TLS 1.2–1.3, ML-KEM hybrids first) |
| `tls12` | TLS 1.0–1.2 only |
| `tls13_pq` | TLS 1.3 with only `X25519MLKEM768`, `SecP256r1MLKEM768`, `SecP384r1MLKEM1024` |
| `tls13_classical` | TLS 1.3 with only X25519 and the NIST curves |

Modules:

- `default`: dial the target via normal DNS.
- `origin`: dial `-origin-address` (e.g. an ingress controller Service) with the target as SNI.
- `edge`: resolve the target with `-edge-resolver` (default `1.1.1.1:53`), so split DNS cannot
  send it to the LAN. A target with no public record reports only `tls_posture_published 0`.

## Metrics

| Metric | Meaning |
|---|---|
| `probe_success` | the default handshake succeeded |
| `tls_posture_handshake_success{variant}` | that restricted handshake succeeded; left out if the server could not be reached |
| `tls_posture_info{version,group,cipher,cert_key,cert_signature}` | what the default handshake negotiated, and the leaf certificate's algorithms |
| `tls_posture_cert_post_quantum` | the leaf certificate has an ML-DSA/SLH-DSA key |
| `tls_posture_published` | `edge` module only: the target is in public DNS |

Reading them:

- requires TLS 1.3: `tls_posture_handshake_success{variant="tls12"} == 0`
- supports PQ: `tls_posture_handshake_success{variant="tls13_pq"} == 1`
- requires PQ: supports PQ and `tls_posture_handshake_success{variant="tls13_classical"} == 0`

Certificates are not verified: the exporter reports posture, not validity.

```bash
docker run --rm -p 8080:8080 ghcr.io/rgorme/tls-posture-exporter
curl 'localhost:8080/probe?target=example.com'
```
