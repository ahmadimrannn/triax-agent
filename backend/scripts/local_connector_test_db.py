"""Run named database tests on a temporary local TLS Postgres server."""

import datetime
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


def main():
    """Create and remove a loopback-only database with disposable data."""
    if not sys.argv[1:]:
        raise RuntimeError("Pass explicit test cases")
    backend = Path(__file__).resolve().parents[1]
    bin_dir = Path(os.environ.get("TRIAX_TEST_POSTGRES_BIN", r"C:\Program Files\PostgreSQL\18\bin"))
    initdb, pg_ctl = bin_dir / "initdb.exe", bin_dir / "pg_ctl.exe"
    if not initdb.is_file() or not pg_ctl.is_file():
        raise RuntimeError("Local PostgreSQL tools are unavailable")
    with tempfile.TemporaryDirectory(prefix="triax_connector_db_") as temporary:
        root = Path(temporary)
        data, log, cert, private = root / "data", root / "postgres.log", root / "server.crt", root / "server.key"
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        now = datetime.datetime.now(datetime.timezone.utc)
        certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
        cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with (root / "init.log").open("w", encoding="utf-8") as output:
            subprocess.run([str(initdb), "-D", str(data), "-U", "connector_test", "--auth=trust", "--no-locale", "--encoding=UTF8"],
                           stdout=output, stderr=subprocess.STDOUT, check=True, creationflags=flags)
        settings = f'-h localhost -p {port} -c ssl=on -c ssl_cert_file="{cert.as_posix()}" -c ssl_key_file="{private.as_posix()}"'
        started = False
        try:
            subprocess.run([str(pg_ctl), "-D", str(data), "-l", str(log), "-o", settings, "-w", "start"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, creationflags=flags)
            started = True
            env = os.environ.copy()
            env.pop("POSTGRES_URI", None)
            env.pop("EVAL_MODE", None)
            env["EVAL_DATABASE_URL"] = f"postgresql://connector_test@localhost:{port}/postgres?sslmode=require"
            env["TRIAX_CONNECTOR_CA_BUNDLE"] = str(cert)
            env["TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS"] = "true"
            env["ENVIRONMENT"] = "development"
            trace_mode = "short" if os.getenv("TRIAX_LOCAL_TEST_DIAGNOSTICS") == "1" else "no"
            result = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--tb={trace_mode}", "-q", *sys.argv[1:]],
                                    cwd=backend, env=env, creationflags=flags,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in result.stdout.splitlines():
                if trace_mode == "short" and line.startswith("E "):
                    line = re.sub(r"(?i)(password\s*=\s*)[^\s]+", r"\1[REDACTED]", line)
                    line = re.sub(r"postgres(?:ql)?://\S+", "[DATABASE URL]", line)
                    print(line, flush=True)
                elif line.startswith("FAILED tests/") or (" passed" in line and (" in " in line or "warnings" in line)):
                    print(line, flush=True)
            print(f"Local test exit code: {result.returncode}", flush=True)
            return result.returncode
        finally:
            if started:
                subprocess.run([str(pg_ctl), "-D", str(data), "-m", "fast", "-w", "stop"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, creationflags=flags)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Local test database failed: {type(exc).__name__}")
        raise SystemExit(1) from None
