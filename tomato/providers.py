import asyncio
import itertools
import json
import random
import time

import httpx

from . import config
from .db import r

client = httpx.AsyncClient(timeout=config.TIMEOUT)
upstream = itertools.cycle([
    httpx.AsyncClient(timeout=config.TIMEOUT, limits=httpx.Limits(max_connections=50, max_keepalive_connections=12))
    for _ in range(8)
])
RETRYABLE = {408, 429, 500, 502, 503, 504}
EWMA = """local old = redis.call('hget', KEYS[1], ARGV[1])
redis.call('hset', KEYS[1], ARGV[1], old and old * 0.8 + ARGV[2] * 0.2 or ARGV[2])"""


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
    return sorted(ordered, key=lambda m: model not in (m["model"], f"{m['provider']}/{m['model']}"))


def cost_inr(model, prompt_tokens, completion_tokens):
    return (prompt_tokens * model["input"] + completion_tokens * model["output"]) / 1e6 * config.USD_INR


def sign(message):
    calls = message.get("tool_calls")
    if not calls or (calls[0].get("extra_content") or {}).get("google", {}).get("thought_signature"):
        return message
    signature = {"google": {"thought_signature": "skip_thought_signature_validator"}}
    return {**message, "tool_calls": [{**calls[0], "extra_content": signature}, *calls[1:]]}


def payload(body, model, stream):
    data = {**body, "model": model["model"], "stream": stream}
    data.pop("stream_options", None)
    if stream:
        data["stream_options"] = {"include_usage": True}
    if model["provider"] == "gemini":
        data["messages"] = [sign(m) for m in data["messages"]]
    else:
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
    pool = next(upstream)
    request = pool.build_request(
        "POST",
        f"{provider['base_url']}/chat/completions",
        json=payload(body, model, stream),
        headers={"Authorization": f"Bearer {provider['key']}"},
    )
    response = await pool.send(request, stream=stream)
    if response.status_code >= 400:
        await response.aread()
        await response.aclose()
        raise httpx.HTTPStatusError(response.text[:500], request=request, response=response)
    if not stream:
        return response.json()
    chunks = events(response, response.aiter_lines())
    held = []
    try:
        async for chunk in chunks:
            if "error" in chunk:
                raise httpx.RemoteProtocolError("stream failed")
            held.append(chunk)
            if has_output(chunk):
                break
        if not held:
            raise httpx.RemoteProtocolError("empty stream")
    except BaseException:
        await chunks.aclose()
        raise

    async def replay():
        try:
            for chunk in held:
                yield chunk
            async for chunk in chunks:
                yield chunk
        finally:
            await chunks.aclose()

    return replay()


def has_output(chunk):
    return any(
        choice.get("finish_reason") or any(choice.get("delta", {}).get(k) for k in ("content", "tool_calls", "refusal"))
        for choice in chunk.get("choices") or []
    )


async def record_failure(provider):
    failures = await r.incr(f"breaker:failures:{provider}")
    await r.expire(f"breaker:failures:{provider}", config.BREAKER_COOLDOWN * 4)
    if failures >= config.BREAKER_THRESHOLD:
        await r.set(f"breaker:open:{provider}", 1, ex=config.BREAKER_COOLDOWN)
    await r.delete(f"breaker:probe:{provider}")


async def breaker_states(names):
    names = list(names)
    if not names:
        return {}
    values = await r.mget([f"breaker:{kind}:{n}" for n in names for kind in ("open", "failures")])
    return {
        n: "open" if is_open else "half-open" if int(failures or 0) >= config.BREAKER_THRESHOLD else "closed"
        for n, is_open, failures in zip(names, values[::2], values[1::2])
    }


async def blocked(name, state):
    if state == "half-open":
        return not await r.set(f"breaker:probe:{name}", 1, nx=True, ex=int(config.TIMEOUT) + 1)
    return state == "open"


async def route(body, models, chaos=frozenset(), stream=False):
    attempts, status, message = [], 503, "No provider available"
    states = await breaker_states({m["provider"] for m in models})
    forced = not any(m["provider"] not in chaos and states[m["provider"]] == "closed" for m in models)
    for model in models:
        name = model["provider"]
        if name in chaos or (not forced and await blocked(name, states[name])):
            reason = "chaos" if name in chaos else "circuit_open"
            attempts.append({"provider": name, "model": model["model"], "error": reason})
            continue
        for attempt in range(config.RETRIES + 1):
            started = time.perf_counter()
            try:
                result = await call(model, body, stream)
            except (httpx.HTTPError, json.JSONDecodeError) as error:
                response = getattr(error, "response", None)
                code = response.status_code if response is not None else 504
                attempts.append({"provider": name, "model": model["model"], "error": code})
                status = code if code in (400, 422, 429, 504) else 502
                message = str(error) or "Provider timeout"
                if code not in RETRYABLE:
                    break
                await record_failure(name)
                if attempt < config.RETRIES:
                    await asyncio.sleep(0.2 * 2**attempt + random.random() / 10)
                continue
            elapsed = (time.perf_counter() - started) * 1000
            async with r.pipeline(transaction=False) as pipe:
                pipe.eval(EWMA, 1, "latency", model["model"], elapsed)
                pipe.delete(f"breaker:failures:{name}", f"breaker:probe:{name}")
                await pipe.execute()
            return model, result, attempts, elapsed
    raise ProviderError(status, message, attempts)
