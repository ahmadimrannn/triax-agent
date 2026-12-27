"""Run approved read-only SQL templates with bound identity parameters."""

import asyncio
import json
import ipaddress
import os
import re
import socket
import ssl
from uuid import uuid4

import psycopg
import certifi
from pydantic import BaseModel, create_model

from connectors.base import Connector, ConnectorResponseTooLarge
from connectors.network import CheckedResolver, allow_insecure_sql

_PARAM = re.compile(r"(?<!:):([a-z_][a-z0-9_]*)")
_ALLOWED_PARAMS = {"email", "phone", "slack_id", "external_id"}
_FIELD_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool}
_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
_COLUMN = rf"(?:{_IDENT}\.)?{_IDENT}"
_SELECT_ITEM = rf"{_COLUMN}(?:\s+AS\s+{_IDENT})?"
_SIMPLE_SELECT = re.compile(
    rf"\s*SELECT\s+(?:\*|{_SELECT_ITEM}(?:\s*,\s*{_SELECT_ITEM})*)"
    rf"\s+FROM\s+(?P<schema>{_IDENT})\.(?P<table>{_IDENT})"
    rf"(?:\s+(?:AS\s+)?(?P<alias>{_IDENT}))?\s+WHERE\s+(?P<where>.+?)\s*",
    re.IGNORECASE | re.ASCII,
)
_CONDITION = re.compile(rf"\s*(?:(?P<left_column>{_COLUMN})\s*=\s*:(?P<right>{_IDENT})|:(?P<left>{_IDENT})\s*=\s*(?P<right_column>{_COLUMN}))\s*", re.IGNORECASE | re.ASCII)


class MysqlTLSContext(ssl.SSLContext):
    """Verify the original hostname while connecting to a checked address."""

    def __new__(cls, hostname: str, cafile: str | None = None):
        context = super().__new__(cls, ssl.PROTOCOL_TLS_CLIENT)
        context.expected_hostname = hostname
        context.load_verify_locations(cafile=cafile or os.getenv("TRIAX_CONNECTOR_CA_BUNDLE") or certifi.where())
        return context

    def __init__(self, hostname: str, cafile: str | None = None):
        pass

    def wrap_bio(self, incoming, outgoing, server_side=False, server_hostname=None, session=None):
        if server_side:
            raise ValueError("Connector TLS context is for clients only")
        return super().wrap_bio(incoming, outgoing, server_side=False,
                                server_hostname=self.expected_hostname, session=session)


def validate_query(query: str, allowed_tables: set[tuple[str, str]], dialect: str, identity_bindings: dict | None = None) -> None:
    """Require one simple SELECT over explicitly allowed qualified tables."""
    if dialect not in {"postgres", "mysql"} or not allowed_tables:
        raise ValueError("SQL dialect and table allowlist are required")
    if any(mark in query for mark in (";", "--", "/*", "*/", "#", "\\", "'", '"', "`", "%", "$")):
        raise ValueError("SQL comments and statement separators are not allowed")
    if ":" in _PARAM.sub("", query):
        raise ValueError("Invalid SQL parameter")
    match = _SIMPLE_SELECT.fullmatch(query)
    if not match:
        raise ValueError("Only a simple qualified SELECT is allowed")
    if (match.group("schema"), match.group("table")) not in allowed_tables:
        raise ValueError("SQL table is outside the allowlist")
    predicates = re.split(r"\s+AND\s+", match.group("where"), flags=re.IGNORECASE | re.ASCII)
    bindings = {} if identity_bindings is None else identity_bindings
    if not isinstance(bindings, dict) or any(key not in _ALLOWED_PARAMS or not isinstance(value, str) or not re.fullmatch(_IDENT, value, re.ASCII) for key, value in bindings.items()):
        raise ValueError("Invalid identity column bindings")
    for predicate in predicates:
        condition = _CONDITION.fullmatch(predicate)
        if not condition or (condition.group("right") or condition.group("left")) not in _ALLOWED_PARAMS:
            raise ValueError("Only bound identity equalities are allowed")
        parameter = condition.group("right") or condition.group("left")
        column = (condition.group("left_column") or condition.group("right_column")).rsplit(".", 1)[-1]
        if column != bindings.get(parameter, parameter):
            raise ValueError("Identity parameter does not match its approved column")


class SqlOutput(BaseModel):
    rows: list[dict]


class SqlConnector(Connector):
    """Execute one named query using a tenant-provided read-only account."""

    name = "sql"
    auth_type = "database_user"
    scope = "read"
    output_schema = SqlOutput

    def __init__(self, config: dict, credentials: dict):
        self.config, self.credentials = config, credentials
        self.row_limit = min(max(int(config.get("row_limit", 100)), 1), 1000)
        self.timeout_seconds = min(max(float(config.get("timeout_seconds", 10)), 0.1), 60)
        self.max_bytes = min(max(int(config.get("max_bytes", 51200)), 1), 51200)
        self.cache_seconds = min(max(int(config.get("cache_seconds", 0)), 0), 300)
        self.tables = {(item["schema"], item["table"]) for item in config["allowed_tables"]}
        self.query = config["query"]
        validate_query(self.query, self.tables, config["dialect"], config.get("identity_bindings"))
        fields = config.get("field_types", {})
        if not isinstance(fields, dict) or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or kind not in _FIELD_TYPES for name, kind in fields.items()):
            raise ValueError("Invalid SQL field types")
        row_schema = create_model("SqlRow", **{name: (_FIELD_TYPES[kind], ...) for name, kind in fields.items()})
        self.output_schema = create_model("SqlRows", rows=(list[row_schema], ...))
        self.required_identity_fields = tuple(sorted(set(_PARAM.findall(self.query))))

    async def execute(self, identity: dict[str, str]) -> dict:
        validate_query(self.query, self.tables, self.config["dialect"], self.config.get("identity_bindings"))
        params = {name: identity[name] for name in self.required_identity_fields}
        query = _PARAM.sub(lambda m: f"%({m.group(1)})s", self.query)
        query = f"SELECT * FROM ({query}) AS triax_limited_rows LIMIT {self.row_limit}"
        fields = list(self.config.get("field_types", {}))
        if self.config["dialect"] == "postgres":
            values = ", ".join(f"'{field}', triax_data.\"{field}\"" for field in fields)
            value = f"json_build_object({values})::text"
        else:
            values = ", ".join(f"'{field}', triax_data.`{field}`" for field in fields)
            value = f"JSON_OBJECT({values})"
        query = (f"SELECT CASE WHEN OCTET_LENGTH({value}) > {self.max_bytes} THEN NULL "
                 f"ELSE {value} END FROM ({query}) AS triax_data")
        resolver = CheckedResolver()
        addresses = await resolver.resolve(self.config["host"], int(self.config["port"]), family=socket.AF_UNSPEC)
        address = addresses[0]["host"]
        insecure = self.config.get("tls", True) is False
        if insecure and (not allow_insecure_sql() or ipaddress.ip_address(address).is_global):
            raise ValueError("SQL TLS is required")
        if self.config["dialect"] == "postgres":
            connection_options = {"host": self.config["host"], "hostaddr": address, "port": self.config["port"],
                                  "dbname": self.config["database"], "user": self.credentials["username"],
                                  "password": self.credentials["password"], "sslmode": "disable" if insecure else "verify-full",
                                  "connect_timeout": int(self.timeout_seconds) + 1}
            if not insecure:
                connection_options["sslrootcert"] = os.getenv("TRIAX_CONNECTOR_CA_BUNDLE") or certifi.where()
            async with await psycopg.AsyncConnection.connect(**connection_options) as conn:
                async with conn.transaction():
                    await conn.execute("SET TRANSACTION READ ONLY")
                    await conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(int(self.timeout_seconds * 1000)),))
                    async with conn.cursor(name=f"triax_{uuid4().hex}") as cur:
                        await cur.execute(query, params)
                        rows = await self._read_rows(cur)
        else:
            import aiomysql
            tls = None if insecure else MysqlTLSContext(self.config["host"])
            connection = await aiomysql.connect(host=address, port=int(self.config["port"]),
                                                user=self.credentials["username"], password=self.credentials["password"],
                                                db=self.config["database"], ssl=tls,
                                                connect_timeout=self.timeout_seconds, autocommit=False)
            try:
                async with connection.cursor(aiomysql.SSCursor) as cur:
                    await cur.execute("SET TRANSACTION READ ONLY")
                    await cur.execute("START TRANSACTION READ ONLY")
                    await asyncio.wait_for(cur.execute(query, params), timeout=self.timeout_seconds)
                    rows = await asyncio.wait_for(self._read_rows(cur), timeout=self.timeout_seconds)
            finally:
                await connection.ensure_closed()
        return {"rows": rows}

    async def _read_rows(self, cursor) -> list[dict]:
        """Stop reading as soon as the encoded result exceeds its limit."""
        rows = []
        size = len(b'{"rows": []}')
        if size > self.max_bytes:
            raise ConnectorResponseTooLarge(size)
        for _ in range(self.row_limit):
            record = await cursor.fetchone()
            if record is None:
                break
            if record[0] is None:
                raise ConnectorResponseTooLarge(self.max_bytes + 1)
            row = json.loads(record[0])
            if not isinstance(row, dict):
                raise ValueError("Invalid SQL result")
            size += len(json.dumps(row, default=str).encode()) + (2 if rows else 0)
            if size > self.max_bytes:
                raise ConnectorResponseTooLarge(size)
            rows.append(row)
        return rows


class SqlSchemaConnector(SqlConnector):
    """Read column suggestions for one explicitly allowed table."""

    def __init__(self, config: dict, credentials: dict, schema: str, table: str):
        if (schema, table) not in {(item["schema"], item["table"]) for item in config["allowed_tables"]}:
            raise ValueError("Table is outside the allowlist")
        self.table_schema, self.table_name = schema, table
        helper = {**config, "allowed_tables": [{"schema": "information_schema", "table": "columns"}],
                  "query": "SELECT columns.column_name, columns.data_type FROM information_schema.columns WHERE columns.table_schema = :email AND columns.table_name = :phone",
                  "identity_bindings": {"email": "table_schema", "phone": "table_name"},
                  "field_types": {"column_name": "string", "data_type": "string"}}
        super().__init__(helper, credentials)
        self.required_identity_fields = ()
        self.cache_seconds = 0

    async def execute(self, identity: dict[str, str]) -> dict:
        """Read only the selected table's column names and types."""
        self.required_identity_fields = ("email", "phone")
        try:
            return await super().execute({"email": self.table_schema, "phone": self.table_name})
        finally:
            self.required_identity_fields = ()
