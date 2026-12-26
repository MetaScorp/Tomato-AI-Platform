import hashlib
import json
import re
import time

import httpx

from . import config
from .db import execute, fetchrow
from .guard import text_of
from .providers import upstream


async def embed(text):
    provider = config.PROVIDERS.get(config.EMBED_PROVIDER)
    if not provider:
        return None
    try:
        response = await next(upstream).post(
            f"{provider['base_url']}/embeddings",
            json={"model": config.EMBED_MODEL, "input": text, "dimensions": config.EMBED_DIM},
            headers={"Authorization": f"Bearer {provider['key']}"},
            timeout=3,
        )
        response.raise_for_status()
        return json.dumps(response.json()["data"][0]["embedding"])
    except (httpx.HTTPError, KeyError, IndexError):
        return None


async def prepare(body, policy):
    messages = body["messages"]
    if body.get("tools") or body.get("n", 1) != 1 or messages[-1]["role"] != "user":
        return None, 0
    query = text_of(messages[-1])
    ignored = {"messages", "stream", "stream_options", "user"}
    context = {
        "messages": messages[:-1],
        "params": {k: v for k, v in body.items() if k not in ignored},
        "policy": policy,
        "literals": re.findall(r"\w*\d\w*|\b(?:not|no|never)\b|n't", query.lower()),
    }
    digest = hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()
    started = time.perf_counter()
    vector = await embed(query)
    return (digest, vector) if vector else None, (time.perf_counter() - started) * 1000


async def lookup(team, key):
    row = await fetchrow(
        """SELECT response, 1 - (embedding <=> $3::vector) AS similarity FROM cache
        WHERE team_id = $1 AND context = $2 AND expires_at > now()
        ORDER BY embedding <=> $3::vector LIMIT 1""",
        team["id"], *key,
    )
    similarity = row["similarity"] if row else None
    hit = row["response"] if row and similarity >= team["cache_threshold"] else None
    return hit, similarity


async def store(team, key, response):
    await execute("DELETE FROM cache WHERE team_id = $1 AND expires_at <= now()", team["id"])
    await execute(
        """INSERT INTO cache (team_id, context, embedding, response, expires_at)
        VALUES ($1, $2, $3::vector, $4, now() + make_interval(secs => $5))""",
        team["id"], *key, response, float(team["cache_ttl"]),
    )
