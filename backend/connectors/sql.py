"""Run approved read-only SQL templates with bound identity parameters."""

import asyncio
import json
import ipaddress
import re
import socket
import ssl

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
_CONDITION = re.compile(rf"\s*(?:{_COLUMN}\s*=\s*:(?P<right>{_IDENT})|:(?P<left>{_IDENT})\s*=\s*{_COLUMN})\s*", re.IGNORECASE | re.ASCII)


def validate_query(query: str, allowed_tables: set[tuple[str, str]], dialect: str) -> None:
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
    for predicate in predicates:
        condition = _CONDITION.fullmatch(predicate)
        if not condition or (condition.group("right") or condition.group("left")) not in _ALLOWED_PARAMS:
            raise ValueError("Only bound identity equalities are allowed")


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
        self.tables = {(item["schema"], item["table"]) for item in config["allowed_tables"]}
        self.query = config["query"]
        validate_query(self.query, self.tables, config["dialect"])
        fields = config.get("field_types", {})
        if not isinstance(fields, dict) or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or kind not in _FIELD_TYPES for name, kind in fields.items()):
            raise ValueError("Invalid SQL field types")
        row_schema = create_model("SqlRow", **{name: (_FIELD_TYPES[kind], ...) for name, kind in fields.items()})
        self.output_schema = create_model("SqlRows", rows=(list[row_schema], ...))
        self.required_identity_fields = tuple(sorted(set(_PARAM.findall(self.query))))

    async def execute(self, identity: dict[str, str]) -> dict:
        validate_query(self.query, self.tables, self.config["dialect"])
        params = {name: identity[name] for name in self.required_identity_fields}
        query = _PARAM.sub(lambda m: f"%({m.group(1)})s", self.query)
        query = f"SELECT * FROM ({query}) AS triax_limited_rows LIMIT {self.row_limit}"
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
                connection_options["sslrootcert"] = certifi.where()
            async with await psycopg.AsyncConnection.connect(**connection_options) as conn:
                async with conn.transaction():
                    await conn.execute("SET TRANSACTION READ ONLY")
                    await conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(int(self.timeout_seconds * 1000)),))
                    async with conn.cursor() as cur:
                        await cur.execute(query, params)
                        names = [column.name for column in cur.description]
                        rows = await cur.fetchmany(self.row_limit)
        else:
            import aiomysql
            tls = None if insecure else ssl.create_default_context()
            connection = await aiomysql.connect(host=address, port=int(self.config["port"]),
                                                user=self.credentials["username"], password=self.credentials["password"],
                                                db=self.config["database"], ssl=tls,
                                                connect_timeout=self.timeout_seconds, autocommit=False)
            try:
                async with connection.cursor() as cur:
                    await cur.execute("SET TRANSACTION READ ONLY")
                    await cur.execute("START TRANSACTION READ ONLY")
                    await asyncio.wait_for(cur.execute(query, params), timeout=self.timeout_seconds)
                    names = [column[0] for column in cur.description]
                    rows = await asyncio.wait_for(cur.fetchmany(self.row_limit), timeout=self.timeout_seconds)
            finally:
                await connection.ensure_closed()
        result = {"rows": [dict(zip(names, row)) for row in rows]}
        response_bytes = len(json.dumps(result, default=str).encode())
        if response_bytes > self.max_bytes:
            raise ConnectorResponseTooLarge(response_bytes)
        return result


class SqlSchemaConnector(SqlConnector):
    """Read column suggestions for one explicitly allowed table."""

    def __init__(self, config: dict, credentials: dict, schema: str, table: str):
        if (schema, table) not in {(item["schema"], item["table"]) for item in config["allowed_tables"]}:
            raise ValueError("Table is outside the allowlist")
        self.table_schema, self.table_name = schema, table
        helper = {**config, "allowed_tables": [{"schema": "information_schema", "table": "columns"}],
                  "query": "SELECT columns.column_name, columns.data_type FROM information_schema.columns WHERE columns.table_schema = :email AND columns.table_name = :phone",
                  "field_types": {"column_name": "string", "data_type": "string"}}
        super().__init__(helper, credentials)
        self.required_identity_fields = ()

    async def execute(self, identity: dict[str, str]) -> dict:
        """Read only the selected table's column names and types."""
        self.required_identity_fields = ("email", "phone")
        try:
            return await super().execute({"email": self.table_schema, "phone": self.table_name})
        finally:
            self.required_identity_fields = ()
