import os
# Import URL parser for host comparison.
from urllib.parse import urlparse

from dotenv import load_dotenv
from pgvector.psycopg import register_vector_async
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer


load_dotenv()

# Read the main database URL.
_MAIN_POSTGRES_URI = os.getenv("POSTGRES_URI")

# Use the eval branch only when eval mode is on.
if os.getenv("EVAL_MODE") == "1":
    # Read the eval branch URL.
    _EVAL_DATABASE_URL = os.getenv("EVAL_DATABASE_URL")
    # Require the eval URL in eval mode.
    if not _EVAL_DATABASE_URL:
        # Refuse to start without an eval database.
        raise RuntimeError("EVAL_MODE=1 requires EVAL_DATABASE_URL.")
    # Compare hosts to protect the main database.
    if _MAIN_POSTGRES_URI and urlparse(_EVAL_DATABASE_URL).hostname == urlparse(_MAIN_POSTGRES_URI).hostname:
        # Refuse same host in eval mode.
        raise RuntimeError("EVAL_DATABASE_URL must use a different host than POSTGRES_URI.")
    # Select the eval database.
    POSTGRES_URI = _EVAL_DATABASE_URL
else:
    # Keep existing behavior in normal mode.
    POSTGRES_URI = _MAIN_POSTGRES_URI

# Require a database URL.
if not POSTGRES_URI:
    # Keep the existing error text.
    raise RuntimeError("POSTGRES_URI is not configured")


pool: AsyncConnectionPool | None = None
checkpointer: AsyncPostgresSaver | None = None


async def configure_connection(conn):
    await register_vector_async(conn)
    schema = os.getenv("EVAL_FIXTURE_SCHEMA")
    if schema:
        import re
        from psycopg import sql
        if os.getenv("EVAL_MODE") != "1" or not re.fullmatch(r"eval_phase40_[a-z0-9_]+", schema):
            raise RuntimeError("Invalid fixture schema")
        await conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))


async def init_db_pool():
    global pool
    global checkpointer

    if pool is not None and not pool.closed:
        return

    pool = AsyncConnectionPool(
        conninfo=POSTGRES_URI,
        min_size=1,
        max_size=20,
        timeout=30.0,
        max_idle=300,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
        configure=configure_connection,
    )

    await pool.open()

    checkpointer = AsyncPostgresSaver(
        pool,
        serde=JsonPlusSerializer(),
    )

    await checkpointer.setup()


async def close_db_pool():
    global pool
    global checkpointer

    if pool is not None:
        await pool.close()

    pool = None
    checkpointer = None


def get_db_connection():
    if pool is None:
        raise RuntimeError(
            "Database pool has not been initialized. "
            "Call init_db_pool() during application startup."
        )

    return pool.connection()


async def fetch_one(
    query: str,
    params: tuple = (),
):
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
            return await cur.fetchone()


async def fetch_all(
    query: str,
    params: tuple = (),
):
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
            return await cur.fetchall()


async def insert_and_return_id(
    query: str,
    params: tuple = (),
):
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
            row = await cur.fetchone()

            return row["id"] if row else None


async def execute(
    query: str,
    params: tuple = (),
):
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
