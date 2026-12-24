import asyncio
import json
import random
import time

import httpx

from . import config
from .db import r

client = httpx.AsyncClient(timeout=config.TIMEOUT, limits=httpx.Limits(max_connections=200))
RETRYABLE = {408, 429, 500, 502, 503, 504}


class ProviderError(Exception):
    def __init__(self, status, message, attempts):
        super().__init__(message)
        self.status, self.message, self.attempts = status, message, attempts


async def candidates(model, policy):
    latency = await r.hgetall("latency")
    keys = {
        "cheapest": lambda m: m["input"] + m["output"],
        "fastest": lambda m: float(latency.get(m["model"], m["latency"])),
        "quality": lambda m: -m["quality"],
    }
    ordered = sorted(config.MODELS, key=keys.get(policy, keys["cheapest"]))
    pinned = [m for m in ordered if model in (m["model"], f"{m['provider']}/{m['model']}")]
    rest = [m for m in ordered if m not in pinned]
    if rest:
        primary = (pinned or rest)[0]["provider"]
        rest.sort(key=lambda m: m["provider"] == primary)
        if not pinned:
            rest.insert(0, rest.pop(next(i for i, m in enumerate(rest) if m == ordered[0])))
    return pinned + rest


def cost_inr(model, prompt_tokens, completion_tokens):
    return (prompt_tokens * model["input"] + completion_tokens * model["output"]) / 1e6 * config.USD_INR


def payload(body, model, stream):
    data = {**body, "model": model["model"], "stream": stream}
    data.pop("stream_options", None)
    if stream:
        data["stream_options"] = {"include_usage": True}
    if model["provider"] != "gemini":
        data["messages"] = [
            {**m, "tool_calls": [{k: v for k, v in t.items() if k != "extra_content"} for t in m["tool_calls"]]}
            if m.get("tool_calls")
            else m
            for m in data["messages"]
        ]
    return data


async def events(response, lines):
    try:
        async for line in lines:
            if line.startswith("data:"):
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                yield json.loads(data)
    finally:
        await response.aclose()


async def call(model, body, stream):
    provider = config.PROVIDERS[model["provider"]]
    request = client.build_request(
        "POST",
        f"{provider['base_url']}/chat/completions",
        json=payload(body, model, stream),
        headers={"Authorization": f"Bearer {provider['key']}"},
    )
    response = await client.send(request, stream=stream)
    if response.status_code >= 400:
        await response.aread()
        await response.aclose()
        raise httpx.HTTPStatusError(response.text[:500], request=request, response=response)
    if not stream:
        return response.json()
    chunks = events(response, response.aiter_lines())
    first = await anext(chunks, None)
    if first is None or "error" in first:
        await chunks.aclose()
        raise httpx.RemoteProtocolError("empty or failed stream")

    async def replay():
        try:
            yield first
            async for chunk in chunks:
                yield chunk
        finally:
            await chunks.aclose()

    return replay()


async def record_failure(provider):
    failures = await r.incr(f"breaker:failures:{provider}")
    await r.expire(f"breaker:failures:{provider}", config.BREAKER_COOLDOWN * 4)
    if failures >= config.BREAKER_THRESHOLD:
        await r.set(f"breaker:open:{provider}", 1, ex=config.BREAKER_COOLDOWN)


async def route(body, models, chaos=frozenset(), stream=False):
    attempts, status, message = [], 503, "No provider available"
    states = await r.mget([f"breaker:open:{m['provider']}" for m in models]) if models else []
    healthy = [m for m, is_open in zip(models, states) if not is_open or m["provider"] in chaos]
    if not any(m["provider"] not in chaos for m in healthy):
        healthy = models
    for model in healthy:
        name = model["provider"]
        if name in chaos:
            attempts.append({"provider": name, "model": model["model"], "error": "chaos"})
            continue
        for attempt in range(config.RETRIES + 1):
            started = time.perf_counter()
            try:
                result = await call(model, body, stream)
            except (httpx.HTTPError, json.JSONDecodeError) as error:
                response = getattr(error, "response", None)
                code = response.status_code if response is not None else 504
                attempts.append({"provider": name, "model": model["model"], "error": code})
                status, message = (code if code < 500 else 502), str(error) or "Provider timeout"
                if code not in RETRYABLE:
                    break
                await record_failure(name)
                if attempt < config.RETRIES:
                    await asyncio.sleep(0.2 * 2**attempt + random.random() / 10)
                continue
            elapsed = (time.perf_counter() - started) * 1000
            previous = float(await r.hget("latency", model["model"]) or elapsed)
            await r.hset("latency", model["model"], previous * 0.8 + elapsed * 0.2)
            await r.delete(f"breaker:failures:{name}")
            return model, result, attempts, elapsed
    raise ProviderError(status, message, attempts)
