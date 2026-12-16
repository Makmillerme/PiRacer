#!/usr/bin/env python3
"""Create local CA + server TLS cert so Android Chrome can install the PWA.

Self-signed leaf certs are NOT enough: Chrome treats interstitial bypass as
insecure → Service Worker fails → «Can't install this app».
Install certs/piracer-ca.crt once on the phone as a CA certificate.
"""
from __future__ import annotations

import ipaddress
import socket
import subprocess
import sys
from pathlib import Path

CERT_DIR = Path(__file__).resolve().parent / "certs"
CA_KEY = CERT_DIR / "piracer-ca.key"
CA_CRT = CERT_DIR / "piracer-ca.crt"
KEY = CERT_DIR / "piracer.key"
CRT = CERT_DIR / "piracer.crt"
CSR = CERT_DIR / "piracer.csr"
CA_CNF = CERT_DIR / "ca.cnf"
SRV_CNF = CERT_DIR / "server.cnf"


def local_ips() -> list[str]:
    ips: list[str] = []
    try:
        out = subprocess.check_output(["hostname", "-I"], text=True, timeout=5)
        for part in out.split():
            try:
                ipaddress.ip_address(part)
                ips.append(part)
            except ValueError:
                pass
    except Exception:
        pass
    if not ips:
        try:
            ips.append(socket.gethostbyname(socket.gethostname()))
        except Exception:
            pass
    # Always include loopback for local checks
    if "127.0.0.1" not in ips:
        ips.append("127.0.0.1")
    return ips


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def ensure_ca() -> None:
    if CA_KEY.is_file() and CA_CRT.is_file():
        return
    _write(
        CA_CNF,
        "\n".join(
            [
                "[req]",
                "distinguished_name = req_distinguished_name",
                "x509_extensions = v3_ca",
                "prompt = no",
                "[req_distinguished_name]",
                "CN = PiRacer Local CA",
                "O = PiRacer",
                "[v3_ca]",
                "basicConstraints = critical, CA:TRUE",
                "keyUsage = critical, keyCertSign, cRLSign",
                "subjectKeyIdentifier = hash",
                "",
            ]
        ),
    )
    subprocess.check_call(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(CA_KEY),
            "-out",
            str(CA_CRT),
            "-days",
            "3650",
            "-config",
            str(CA_CNF),
        ]
    )


def issue_server_cert(ips: list[str]) -> None:
    san = ["DNS:piracer.local", "DNS:piracer"]
    for ip in ips:
        san.append(f"IP:{ip}")
    san_line = ",".join(san)
    _write(
        SRV_CNF,
        "\n".join(
            [
                "[req]",
                "distinguished_name = req_distinguished_name",
                "req_extensions = v3_req",
                "prompt = no",
                "[req_distinguished_name]",
                "CN = piracer.local",
                "O = PiRacer",
                "[v3_req]",
                "basicConstraints = CA:FALSE",
                "keyUsage = digitalSignature, keyEncipherment",
                "extendedKeyUsage = serverAuth",
                "subjectAltName = " + san_line,
                "",
            ]
        ),
    )
    subprocess.check_call(
        [
            "openssl",
            "req",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(KEY),
            "-out",
            str(CSR),
            "-config",
            str(SRV_CNF),
        ]
    )
    subprocess.check_call(
        [
            "openssl",
            "x509",
            "-req",
            "-in",
            str(CSR),
            "-CA",
            str(CA_CRT),
            "-CAkey",
            str(CA_KEY),
            "-CAcreateserial",
            "-out",
            str(CRT),
            "-days",
            "825",
            "-extensions",
            "v3_req",
            "-extfile",
            str(SRV_CNF),
        ]
    )
    print(f"OK CA={CA_CRT}")
    print(f"OK CERT={CRT} SAN={san_line}")


def main() -> int:
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    ensure_ca()
    issue_server_cert(local_ips())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
