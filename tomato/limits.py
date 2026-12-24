import time
import uuid
from datetime import datetime, timezone

from .db import r


async def allow_request(key_id, rpm):
    name, now, member = f"rpm:{key_id}", time.time(), uuid.uuid4().hex
    async with r.pipeline(transaction=True) as pipe:
        pipe.zremrangebyscore(name, 0, now - 60)
        pipe.zadd(name, {member: now})
        pipe.zcard(name)
        pipe.expire(name, 61)
        count = (await pipe.execute())[2]
    if count >= rpm:
        await r.zrem(name, member)
        return False
    return True


def usage_key(team_id):
    return f"usage:{team_id}:{datetime.now(timezone.utc):%Y-%m}"


async def usage(team_id):
    values = await r.hgetall(usage_key(team_id))
    return int(values.get("tokens", 0)), float(values.get("inr", 0))


async def over_budget(team):
    tokens, inr = await usage(team["id"])
    if team["token_budget"] is not None and tokens >= team["token_budget"]:
        return f"Monthly token budget of {team['token_budget']} exhausted"
    if team["budget_inr"] is not None and inr >= team["budget_inr"]:
        return f"Monthly budget of ₹{team['budget_inr']} exhausted"


async def charge(team_id, tokens, inr):
    async with r.pipeline(transaction=True) as pipe:
        pipe.hincrby(usage_key(team_id), "tokens", tokens)
        pipe.hincrbyfloat(usage_key(team_id), "inr", inr)
        await pipe.execute()
