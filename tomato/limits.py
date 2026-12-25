import calendar
import time
import uuid
from datetime import datetime, timezone

from .db import r

ADMIT = """
local now = tonumber(ARGV[1])
redis.call('zremrangebyscore', KEYS[1], 0, now - 60)
if redis.call('zcard', KEYS[1]) >= tonumber(ARGV[2]) then
  local first = redis.call('zrange', KEYS[1], 0, 0, 'withscores')[2]
  return {1, math.ceil((first and first + 60 or now + 60) - now)}
end
redis.call('zremrangebyscore', KEYS[3], 0, now)
local tokens = tonumber(redis.call('hget', KEYS[2], 'tokens') or 0)
local inr = tonumber(redis.call('hget', KEYS[2], 'inr') or 0)
for _, hold in ipairs(redis.call('zrange', KEYS[3], 0, -1)) do
  local t, c = string.match(hold, '^%w+:(%d+):(.+)$')
  tokens, inr = tokens + t, inr + c
end
if ARGV[4] ~= '' and tokens >= tonumber(ARGV[4]) then return {2, 0} end
if ARGV[5] ~= '' and inr >= tonumber(ARGV[5]) then return {3, 0} end
redis.call('zadd', KEYS[1], now, ARGV[3])
redis.call('expire', KEYS[1], 61)
redis.call('zadd', KEYS[3], now + 120, ARGV[3] .. ':' .. ARGV[6] .. ':' .. ARGV[7])
redis.call('expire', KEYS[3], 120)
return {0, 0}
"""


def usage_key(team_id):
    return f"usage:{team_id}:{datetime.now(timezone.utc):%Y-%m}"


async def admit(team, tokens, inr):
    member = uuid.uuid4().hex
    limits = ["" if team[k] is None else team[k] for k in ("token_budget", "budget_inr")]
    code, retry_after = await r.eval(
        ADMIT, 3, f"rpm:{team['key_id']}", usage_key(team["id"]), f"holds:{team['id']}",
        time.time(), team["rpm"], member, *limits, tokens, inr,
    )
    return code, retry_after, f"{member}:{tokens}:{inr}"


async def release(team_id, hold):
    await r.zrem(f"holds:{team_id}", hold)


async def usage(team_id):
    values = await r.hgetall(usage_key(team_id))
    return int(values.get("tokens", 0)), float(values.get("inr", 0))


def forecast(spent, budget):
    now = datetime.now(timezone.utc)
    elapsed = now.day - 1 + (now.hour * 3600 + now.minute * 60) / 86400
    daily = spent / max(elapsed, 1)
    return {
        "projected_inr": daily * calendar.monthrange(now.year, now.month)[1],
        "days_left": max(budget - spent, 0) / daily if budget is not None and daily else None,
    }


async def charge(team_id, tokens, inr, hold=None):
    async with r.pipeline(transaction=True) as pipe:
        pipe.hincrby(usage_key(team_id), "tokens", tokens)
        pipe.hincrbyfloat(usage_key(team_id), "inr", inr)
        if hold:
            pipe.zrem(f"holds:{team_id}", hold)
        await pipe.execute()
