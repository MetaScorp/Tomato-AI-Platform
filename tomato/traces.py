import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone

from redis.exceptions import ResponseError

from .db import pool, r

STREAM, GROUP = "traces", "writers"
PENDING = set()
LOCK = asyncio.Lock()
COLUMNS = (
    "id ts team_id route provider model variant status prompt_tokens completion_tokens cost_inr "
    "latency_ms overhead_ms cache_hit fallback attempts shadow_of request response session decision"
).split()
INSERT = (
    f"INSERT INTO traces ({','.join(COLUMNS)}) "
    f"VALUES ({','.join(f'${i + 1}' for i in range(len(COLUMNS)))}) ON CONFLICT DO NOTHING"
)


async def emit(**trace):
    trace.setdefault("id", uuid.uuid4().hex)
    trace["ts"] = datetime.now(timezone.utc).isoformat()
    task = asyncio.create_task(enqueue(json.dumps(trace)))
    PENDING.add(task)
    task.add_done_callback(PENDING.discard)


async def enqueue(data):
    try:
        await r.xadd(STREAM, {"data": data}, maxlen=100_000, approximate=True)
    except Exception:
        logging.exception("Trace enqueue failed")


async def ensure_group(stream, group):
    try:
        await r.xgroup_create(stream, group, id="0", mkstream=True)
    except ResponseError as error:
        if "BUSYGROUP" not in str(error):
            raise


async def drain(block=None):
    async with LOCK:
        return await write(block)


async def write(block):
    if PENDING:
        await asyncio.wait(PENDING)
    await ensure_group(STREAM, GROUP)
    claimed = (await r.xautoclaim(STREAM, GROUP, "writer", min_idle_time=30_000, count=100))[1]
    fresh = await r.xreadgroup(GROUP, "writer", {STREAM: ">"}, count=200, block=block)
    entries = claimed + (fresh[0][1] if fresh else [])
    if not entries:
        return 0
    rows = []
    for _, fields in entries:
        trace = json.loads(fields["data"])
        trace["ts"] = datetime.fromisoformat(trace["ts"])
        rows.append([trace.get(c) for c in COLUMNS])
    await (await pool()).executemany(INSERT, rows)
    ids = [entry_id for entry_id, _ in entries]
    await r.xack(STREAM, GROUP, *ids)
    await r.xdel(STREAM, *ids)
    return len(rows)
