"""Run a connector test on a disposable loopback-only MySQL server."""

import datetime
import importlib.util
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


def main():
    """Create synthetic data, run the selected test, and stop only this server."""
    backend = Path(__file__).resolve().parents[1]
    mysql_bin = Path(os.getenv("TRIAX_TEST_MYSQL_BIN", r"C:\Program Files\MySQL\MySQL Server 8.0\bin"))
    server, client, admin = (mysql_bin / name for name in ("mysqld.exe", "mysql.exe", "mysqladmin.exe"))
    if not all(path.is_file() for path in (server, client, admin)):
        raise RuntimeError("Local MySQL tools are unavailable")
    driver_available = importlib.util.find_spec("aiomysql") is not None
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with tempfile.TemporaryDirectory(prefix="triax_mysql_") as temporary:
        root = Path(temporary).resolve()
        if not root.is_relative_to(Path(tempfile.gettempdir()).resolve()):
            raise RuntimeError("Unexpected temporary directory")
        data, cert, private, init, log = (root / name for name in ("data", "server.crt", "server.key", "init.sql", "mysql.log"))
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
        private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        root_password, reader_password = secrets.token_hex(24), secrets.token_hex(24)
        init.write_text(f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{root_password}';\n", encoding="utf-8")
        data.mkdir()
        subprocess.run([str(server), "--no-defaults", "--initialize-insecure", f"--basedir={mysql_bin.parent}", f"--datadir={data}"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, creationflags=flags)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([str(server), "--no-defaults", f"--basedir={mysql_bin.parent}", f"--datadir={data}",
            f"--port={port}", "--bind-address=127.0.0.1", "--skip-log-bin", f"--ssl-ca={cert}",
            f"--ssl-cert={cert}", f"--ssl-key={private}", f"--init-file={init}", f"--log-error={log}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        env = os.environ.copy()
        env["MYSQL_PWD"] = root_password
        options = ["--no-defaults", "--protocol=TCP", "--host=localhost", f"--port={port}", "--user=root",
                   "--ssl-mode=VERIFY_IDENTITY", f"--ssl-ca={cert}"]
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Disposable MySQL server exited during startup")
                ping = subprocess.run([str(admin), *options, "ping"], env=env, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, creationflags=flags)
                if ping.returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Disposable MySQL server did not become ready")
            setup = ("CREATE DATABASE triax_demo; "
                     "CREATE TABLE triax_demo.orders (email VARCHAR(255), status LONGTEXT); "
                     "INSERT INTO triax_demo.orders VALUES ('buyer@example.com', 'shipped'), ('large@example.com', REPEAT('x', 100000)); "
                     f"CREATE USER 'reader'@'localhost' IDENTIFIED BY '{reader_password}'; "
                     "GRANT SELECT ON triax_demo.* TO 'reader'@'localhost';")
            subprocess.run([str(client), *options], input=setup, text=True, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=True, creationflags=flags)
            smoke_sql = ("SELECT CASE WHEN OCTET_LENGTH(JSON_OBJECT('status', orders.status)) > 51200 "
                         "THEN NULL ELSE JSON_OBJECT('status', orders.status) END FROM triax_demo.orders "
                         "WHERE orders.email = 'buyer@example.com' LIMIT 1; "
                         "SELECT CASE WHEN OCTET_LENGTH(JSON_OBJECT('status', orders.status)) > 51200 "
                         "THEN NULL ELSE JSON_OBJECT('status', orders.status) END FROM triax_demo.orders "
                         "WHERE orders.email = 'large@example.com' LIMIT 1;")
            smoke = subprocess.run([str(client), *options, "--batch", "--skip-column-names"], input=smoke_sql,
                                   text=True, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   check=True, creationflags=flags)
            if '"shipped"' not in smoke.stdout or "NULL" not in smoke.stdout.splitlines():
                raise RuntimeError("Local MySQL SQL and TLS smoke check failed")
            print("Local MySQL SQL and TLS smoke check passed.", flush=True)
            if not driver_available:
                print("MySQL connector test blocked: aiomysql is not installed.", flush=True)
                return 2
            test_env = env.copy()
            test_env.pop("MYSQL_PWD", None)
            test_env.update({"TRIAX_TEST_MYSQL_HOST": "localhost", "TRIAX_TEST_MYSQL_PORT": str(port),
                             "TRIAX_TEST_MYSQL_PASSWORD": reader_password, "TRIAX_CONNECTOR_CA_BUNDLE": str(cert),
                             "TRIAX_ALLOW_PRIVATE_CONNECTOR_HOSTS": "true", "ENVIRONMENT": "development"})
            result = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--tb=no", "-q",
                                     "tests/test_mysql_connector_local.py"], cwd=backend, env=test_env, creationflags=flags,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in result.stdout.splitlines():
                if line.startswith("FAILED tests/") or (" passed" in line and " in " in line):
                    print(line, flush=True)
            return result.returncode
        finally:
            if process.poll() is None:
                subprocess.run([str(admin), *options, "shutdown"], env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=flags, timeout=30)
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=30)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Local MySQL connector test failed: {type(exc).__name__}", flush=True)
        raise SystemExit(1) from None
