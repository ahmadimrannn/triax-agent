"""Check SQL streaming limits and pinned MySQL TLS hostname verification."""

import asyncio
import datetime
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from connectors.base import ConnectorResponseTooLarge
from connectors.sql import MysqlTLSContext, SqlConnector


def connector(limit=64):
    return SqlConnector({"dialect": "postgres", "host": "db.example", "port": 5432,
        "database": "orders", "allowed_tables": [{"schema": "public", "table": "orders"}],
        "query": "SELECT orders.status FROM public.orders WHERE orders.email = :email",
        "field_types": {"status": "string"}, "max_bytes": limit}, {})


class Cursor:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.reads = 0

    async def fetchone(self):
        self.reads += 1
        return next(self.rows, None)


@pytest.mark.asyncio
async def test_sql_stream_stops_at_size_cap():
    cursor = Cursor([('{"status": "' + 'x' * 30 + '"}',)] * 50)
    with pytest.raises(ConnectorResponseTooLarge):
        await connector()._read_rows(cursor)
    assert cursor.reads == 2


@pytest.mark.asyncio
async def test_sql_rejects_server_side_oversized_row():
    cursor = Cursor([(None,), ('{"status":"never read"}',)])
    with pytest.raises(ConnectorResponseTooLarge):
        await connector()._read_rows(cursor)
    assert cursor.reads == 1


@pytest.mark.asyncio
async def test_empty_sql_result_respects_size_cap():
    with pytest.raises(ConnectorResponseTooLarge):
        await connector(limit=1)._read_rows(Cursor([]))


@pytest.mark.asyncio
async def test_mysql_tls_checks_dns_name_with_pinned_ip(tmp_path):
    hostname = "db.example.test"
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256()))
    cert_file = tmp_path / "cert.pem"
    key_file = tmp_path / "key.pem"
    cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(str(cert_file), str(key_file))
    names = []
    server_context.set_servername_callback(lambda sock, name, context: names.append(name))

    async def handle(reader, writer):
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=server_context)
    try:
        port = server.sockets[0].getsockname()[1]
        client = MysqlTLSContext(hostname, str(cert_file))
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=client,
                                                       server_hostname="127.0.0.1")
        writer.close()
        await writer.wait_closed()
        assert names == [hostname]
        wrong = MysqlTLSContext("wrong.example.test", str(cert_file))
        with pytest.raises(ssl.SSLCertVerificationError):
            await asyncio.open_connection("127.0.0.1", port, ssl=wrong, server_hostname="127.0.0.1")
    finally:
        server.close()
        await server.wait_closed()
