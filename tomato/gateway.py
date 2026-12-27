import asyncio
import difflib
import json
import random
import time
import uuid

import anyio
from fastapi import APIRouter, BackgroundTasks, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from . import cache, config, guard, limits, prompts, providers, traces
from .auth import team_for

router = APIRouter()


def fail(status, message, code, headers=None):
    kind = "insufficient_quota" if code == "budget_exceeded" else "invalid_request_error"
    return JSONResponse({"error": {"message": message, "type": kind, "code": code}}, status, headers)


def sse(data):
    return f"data: {json.dumps(data)}\n\n"


def tokens_of(usage):
    prompt = usage.get("prompt_tokens", 0)
    total = usage.get("total_tokens") or prompt + usage.get("completion_tokens", 0)
    return prompt, total - prompt


def as_chunks(response, include_usage):
    base = {k: response[k] for k in ("id", "model", "created") if k in response} | {"object": "chat.completion.chunk"}
    message = response["choices"][0]["message"]
    delta = {k: v for k, v in message.items() if v is not None}
    if delta.get("tool_calls"):
        delta["tool_calls"] = [{"index": i, **t} for i, t in enumerate(delta["tool_calls"])]
    reason = response["choices"][0].get("finish_reason", "stop")
    yield sse({**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]})
    yield sse({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": reason}]})
    if include_usage:
        yield sse({**base, "choices": [], "usage": response.get("usage")})
    yield "data: [DONE]\n\n"


async def finish(team, trace, model, usage, content, hold):
    prompt, completion = tokens_of(usage)
    inr = providers.cost_inr(model, prompt, completion)
    await limits.charge(team["id"], prompt + completion, inr, hold)
    await traces.emit(
        **trace, status=200, provider=model["provider"], model=model["model"], prompt_tokens=prompt,
        completion_tokens=completion, cost_inr=inr, response=guard.redact(content or "")[:4000],
    )


async def shadow(team, trace, body, content):
    target = team["shadow"]
    if not target or random.random() >= target.get("rate", 1):
        return
    models = [m for m in config.MODELS if m["model"] == target["model"]]
    try:
        model, response, _, elapsed = await providers.route(body, models)
    except providers.ProviderError:
        return
    answer = response["choices"][0]["message"].get("content") or ""
    similarity = difflib.SequenceMatcher(None, content or "", answer).ratio()
    prompt, completion = tokens_of(response.get("usage") or {})
    await traces.emit(
        team_id=team["id"], shadow_of=trace["id"], route=trace["route"], provider=model["provider"],
        model=model["model"], status=200, latency_ms=elapsed, prompt_tokens=prompt, completion_tokens=completion,
        cost_inr=providers.cost_inr(model, prompt, completion), response=guard.redact(answer)[:4000],
        attempts=[{"similarity": round(similarity, 3)}], variant="shadow",
    )


async def after(team, trace, body, state):
    if state.get("content") is not None:
        await shadow(team, trace, body, state["content"])
        if config.INLINE_WORKER:
            await traces.drain()


@router.get("/v1/models")
async def models():
    return {"object": "list", "data": [{"id": m["model"], "object": "model", "owned_by": m["provider"]} for m in config.MODELS]}


@router.post("/v1/chat/completions")
async def chat(
    request: Request,
    background: BackgroundTasks,
    authorization: str = Header(""),
    x_tomato_chaos: str = Header(""),
    x_tomato_route: str = Header("default"),
    x_tomato_session: str | None = Header(None),
):
    started = time.perf_counter()
    decision, hold = {}, None
    trace = {
        "id": uuid.uuid4().hex, "route": x_tomato_route, "session": x_tomato_session,
        "decision": decision, "cache_hit": False, "fallback": False,
    }
    tracking = {"X-Tomato-Trace-Id": trace["id"]}
    timings, last = decision.setdefault("timings_ms", {}), [started]

    def mark(step):
        now = time.perf_counter()
        timings[step] = round((now - last[0]) * 1000, 1)
        last[0] = now

    if config.INLINE_WORKER:
        background.add_task(traces.drain)

    async def reject(status, message, code, headers=None, **extra):
        if hold:
            await limits.release(trace["team_id"], hold)
        elapsed = (time.perf_counter() - started) * 1000
        await traces.emit(**{**trace, "status": status, "latency_ms": elapsed, **extra})
        response = fail(status, message, code, {**tracking, **(headers or {})})
        response.background = background
        return response

    team = await team_for(authorization)
    if not team:
        return await reject(401, "Invalid API key", "invalid_api_key")
    trace["team_id"] = team["id"]
    mark("auth")
    try:
        raw = await request.body()
        body = json.loads(raw)
        messages = list(body["messages"])
        if spec := body.pop("prompt", None):
            prompt = await prompts.get(spec["name"], spec.get("version"))
            if not prompt:
                return await reject(404, "Prompt not found", "prompt_not_found")
            decision["prompt"] = f"{prompt['name']}@v{prompt['version']}"
            messages.insert(0, {"role": "system", "content": prompts.render(prompt["template"], spec.get("variables", {}))})
        if not messages:
            raise ValueError("messages must not be empty")
        body["messages"] = messages
        safe = guard.scrub(body)
        redacted, body = safe != body, safe
        clean = body["messages"]
        user_text = "\n".join(guard.text_of(m) for m in clean if m["role"] == "user")
        estimate = len(raw) // 4 + int(body.get("max_completion_tokens") or body.get("max_tokens") or 256)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        return await reject(400, f"Invalid request: {error}", "invalid_request")
    decision["pii_redacted"] = redacted
    trace["request"] = json.dumps(clean, ensure_ascii=False)[-4000:]

    mark("guardrails")
    price = max((providers.cost_inr(m, estimate, 0) for m in config.MODELS), default=0)
    code, retry_after, held = await limits.admit(team, estimate, price)
    mark("limits")
    if code == 1:
        message = f"Rate limit of {team['rpm']} requests per minute exceeded"
        return await reject(429, message, "rate_limit_exceeded", {"Retry-After": str(retry_after)})
    if code:
        limit = f"token budget of {team['token_budget']}" if code == 2 else f"budget of ₹{team['budget_inr']}"
        return await reject(429, f"Monthly {limit} exhausted", "budget_exceeded")
    hold = held

    if topic := guard.blocked_topic(user_text, team["blocked_topics"]):
        return await reject(400, f"Request blocked by topic policy: {topic}", "content_blocked")

    stream = bool(body.get("stream"))
    include_usage = bool((body.get("stream_options") or {}).get("include_usage"))
    policy = team["routes"].get(x_tomato_route, team["policy"])
    model_name = body.get("model", "auto")
    test = team["ab"]
    if test and not any(m["model"] == model_name for m in config.MODELS):
        trace["variant"] = "b" if random.random() < test["share"] else "a"
        if trace["variant"] == "b":
            model_name = test["model"]
    chaos = {part.strip().removeprefix("fail-provider=") for part in x_tomato_chaos.split(",") if part.strip()}
    state = {}
    background.add_task(after, team, trace, body, state)

    skip_cache = chaos or redacted or not team["cache_ttl"]
    key, embed_ms = (None, 0) if skip_cache else await cache.prepare({**body, "model": model_name}, policy)
    hit, similarity = await cache.lookup(team, key) if key else (None, None)
    mark("cache")
    decision.update(policy=policy, similarity=similarity, threshold=team["cache_threshold"], embed_ms=round(embed_ms, 1))
    if hit:
        hit["usage"] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        content = hit["choices"][0]["message"].get("content")
        await limits.release(team["id"], hold)
        await traces.emit(
            **{**trace, "cache_hit": True}, status=200, cost_inr=0, prompt_tokens=0, completion_tokens=0,
            latency_ms=(time.perf_counter() - started) * 1000, response=guard.redact(content or "")[:4000],
        )
        headers = {**tracking, "X-Tomato-Cache": "hit"}
        if stream:
            return StreamingResponse(as_chunks(hit, include_usage), media_type="text/event-stream", headers=headers, background=background)
        return JSONResponse(hit, headers=headers, background=background)

    schema = guard.schema_of(body)
    upstream_stream = stream and schema is None and not team["blocked_topics"]
    ordered = await providers.candidates(model_name, policy)
    mark("routing")
    decision["candidates"] = [m["model"] for m in ordered]
    try:
        model, result, attempts, upstream_ms = await providers.route(body, ordered, chaos, upstream_stream)
    except providers.ProviderError as error:
        return await reject(error.status, error.message, "provider_error", attempts=error.attempts, fallback=bool(error.attempts))
    overhead = (time.perf_counter() - started) * 1000 - upstream_ms - embed_ms
    mark("provider")
    trace.update(attempts=attempts, fallback=bool(attempts), overhead_ms=overhead)
    decision["upstream_ms"] = round(upstream_ms, 1)
    headers = {
        **tracking, "X-Tomato-Provider": model["provider"], "X-Tomato-Model": model["model"], "X-Tomato-Cache": "miss",
        "X-Tomato-Fallback": str(bool(attempts)).lower(), "X-Tomato-Overhead-Ms": f"{overhead:.1f}",
    }

    if upstream_stream:
        queue, content, seen = asyncio.Queue(), [], {"usage": None, "finish": None, "error": None}

        async def pump():
            try:
                async for chunk in result:
                    seen["usage"] = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage") or seen["usage"]
                    for choice in chunk.get("choices") or []:
                        content.append(choice.get("delta", {}).get("content") or "")
                        seen["finish"] = choice.get("finish_reason") or seen["finish"]
                    queue.put_nowait(chunk)
            except Exception as error:
                seen["error"] = type(error).__name__
                await providers.record_failure(model["provider"])
            finally:
                queue.put_nowait(None)

        async def relay():
            upstream = asyncio.create_task(pump())
            try:
                while (chunk := await queue.get()) is not None:
                    if chunk.get("choices") or include_usage:
                        yield sse(chunk)
                if seen["error"]:
                    yield sse({"error": {"message": f"Upstream stream failed: {seen['error']}", "code": "provider_error"}})
            finally:
                with anyio.CancelScope(shield=True):
                    await asyncio.wait([upstream], timeout=config.TIMEOUT)
                    upstream.cancel()
                    text = "".join(content)
                    guess = {"prompt_tokens": len(trace["request"]) // 4, "completion_tokens": len(text) // 4}
                    trace["latency_ms"] = (time.perf_counter() - started) * 1000
                    await finish(team, trace, model, seen["usage"] or guess, text, hold)
                    if not seen["error"] and seen["finish"] == "stop":
                        state["content"] = text
                        if key:
                            await cache.store(team, key, {
                                "id": f"chatcmpl-{trace['id']}", "object": "chat.completion", "model": model["model"],
                                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                            })
            yield "data: [DONE]\n\n"

        return StreamingResponse(relay(), media_type="text/event-stream", headers=headers, background=background)

    usage = result.get("usage") or {}
    message = result["choices"][0]["message"]
    if schema is not None and not message.get("tool_calls"):
        content, problem = guard.schema_error(message.get("content"), schema)
        if problem:
            repair = [
                {"role": "assistant", "content": content},
                {"role": "user", "content": f"Your reply failed validation: {problem}. Reply with only corrected JSON matching this schema: {json.dumps(schema)}"},
            ]
            try:
                model, retry, more, _ = await providers.route(
                    {**body, "messages": clean + repair}, await providers.candidates(model["model"], policy), chaos
                )
            except providers.ProviderError as error:
                prompt_tokens, completion = tokens_of(usage)
                inr = providers.cost_inr(model, prompt_tokens, completion)
                await limits.charge(team["id"], prompt_tokens + completion, inr)
                return await reject(error.status, error.message, "provider_error", attempts=error.attempts,
                                    cost_inr=inr, prompt_tokens=prompt_tokens, completion_tokens=completion)
            usage = {k: sum(tokens_of(u)[i] for u in (usage, retry.get("usage") or {})) for i, k in enumerate(("prompt_tokens", "completion_tokens"))}
            usage["total_tokens"] = sum(usage.values())
            result = {**retry, "usage": usage}
            message = result["choices"][0]["message"]
            content, problem = guard.schema_error(message.get("content"), schema)
        if problem:
            trace["latency_ms"] = (time.perf_counter() - started) * 1000
            prompt_tokens, completion = tokens_of(usage)
            inr = providers.cost_inr(model, prompt_tokens, completion)
            await limits.charge(team["id"], prompt_tokens + completion, inr)
            return await reject(422, f"Output failed schema validation: {problem}", "schema_validation_failed",
                                cost_inr=inr, prompt_tokens=prompt_tokens, completion_tokens=completion)
        message["content"] = content
    content = message.get("content")
    if topic := guard.blocked_topic(content or "", team["blocked_topics"]):
        message["content"] = f"This response was withheld by the topic policy: {topic}"
        key = None
    trace["latency_ms"] = (time.perf_counter() - started) * 1000
    await finish(team, trace, model, usage, content, hold)
    if result["choices"][0].get("finish_reason") == "stop":
        state["content"] = content
        if key:
            await cache.store(team, key, result)
    if stream:
        return StreamingResponse(as_chunks(result, include_usage), media_type="text/event-stream", headers=headers, background=background)
    return JSONResponse(result, headers=headers, background=background)