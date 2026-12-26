import asyncio
import hashlib
import json
import os
import random
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
DELAY = float(os.getenv("MOCK_DELAY", "0"))
JITTER = float(os.getenv("MOCK_JITTER", "0"))


@app.post("/{provider}/embeddings")
async def embeddings(request: Request):
    vector = [0.0] * 768
    for word in re.findall(r"\w+", (await request.json())["input"].lower()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 768] += 1
    return {"data": [{"embedding": vector}]}


@app.post("/{provider}/chat/completions")
async def chat(provider: str, request: Request):
    body = await request.json()
    last = body["messages"][-1]
    text = str(last.get("content"))
    await asyncio.sleep(DELAY * random.uniform(1 - JITTER, 1 + JITTER))
    if f"break-{provider}" in text:
        return JSONResponse({"error": "rate limited"}, 429)
    message = {"role": "assistant", "content": f"{provider}: {text}"}
    if "leak" in text:
        message["content"] = "we love politics"
    if "give json" in text:
        message["content"] = "not json"
    elif "failed validation" in text:
        message["content"] = '{"ok": true}'
    if body.get("tools") and last["role"] == "user":
        order = re.search(r"TOM-\d+", text)
        message = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": "issue_refund", "arguments": json.dumps({"order_id": order[0] if order else "x", "reason": "spoiled"})},
        }]}
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    base = {"id": "mock", "model": body["model"], "created": 0}
    finish = "tool_calls" if message.get("tool_calls") else "stop"
    if not body.get("stream"):
        return {**base, "object": "chat.completion", "choices": [{"index": 0, "message": message, "finish_reason": finish}], "usage": usage}

    async def chunks():
        if f"stutter-{provider}" in text:
            yield f"data: {json.dumps({**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant'}}]})}\n\n"
            yield 'data: {"error": "overloaded"}\n\n'
            return
        delta = dict(message)
        if delta.get("tool_calls"):
            delta["tool_calls"] = [{"index": 0, **delta["tool_calls"][0]}]
        for choices in ([{"index": 0, "delta": delta, "finish_reason": None}], [{"index": 0, "delta": {}, "finish_reason": finish}]):
            yield f"data: {json.dumps({**base, 'choices': choices})}\n\n"
            await asyncio.sleep(0.3 if "slow" in text else 0)
        yield f"data: {json.dumps({**base, 'choices': [], 'usage': usage})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(chunks(), media_type="text/event-stream")
