import asyncio
import json
from pathlib import Path

import asyncpg
import redis.asyncio as redis

from . import config

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
r = redis.from_url(
    config.REDIS_URL, decode_responses=True, socket_connect_timeout=2, socket_timeout=5
)
_pool = None
_lock = asyncio.Lock()


async def _codec(conn):
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def pool():
    global _pool
    if _pool is None:
        async with _lock:
            if _pool is None:
                conn = await asyncpg.connect(config.DATABASE_URL, statement_cache_size=0)
                try:
                    async with conn.transaction():
                        await conn.execute("SELECT pg_advisory_xact_lock(7001)")
                        await conn.execute(SCHEMA)
                finally:
                    await conn.close()
                _pool = await asyncpg.create_pool(
                    config.DATABASE_URL, min_size=0, max_size=20, init=_codec, statement_cache_size=0
                )
    return _pool


async def fetch(sql, *args):
    return [dict(row) for row in await (await pool()).fetch(sql, *args)]


async def fetchrow(sql, *args):
    row = await (await pool()).fetchrow(sql, *args)
    return dict(row) if row else None


async def execute(sql, *args):
    return await (await pool()).execute(sql, *args)
