import asyncio
import json
import os
import sys
import uuid

import httpx

BASE = os.getenv("GATEWAY_URL", "http://localhost:8000")
ADMIN = {"Authorization": f"Bearer {os.getenv('ADMIN_TOKEN', '')}"}
PHONE = "9876543210"
failed = []


def check(name, passed, detail=""):
    print(f"{'PASS' if passed else 'FAIL'}  {name}" + ("" if passed else f"  -> {detail}"))
    if not passed:
        failed.append(name)


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=120) as http:
        async def team(**options):
            response = await http.post("/api/eval/team", json=options, headers=ADMIN)
            response.raise_for_status()
            return {"Authorization": f"Bearer {response.json()['api_key']}"}

        async def ask(headers, text=None, **extra):
            body = {"model": "auto", "messages": [{"role": "user", "content": text or f"Reply OK. {uuid.uuid4().hex}"}], **extra}
            return await http.post("/v1/chat/completions", json=body, headers=headers)

        def content(response):
            return response.json()["choices"][0]["message"]["content"] or "" if response.is_success else response.text

        providers = (await http.get("/api/eval/providers", headers=ADMIN)).json()["providers"]
        check("two or more providers", len(providers) >= 2, providers)
        key = await team()
        response = await ask(key)
        check("chat completion", response.status_code == 200, response.text)
        response = await ask(key, stream=True)
        check("streaming", response.text.rstrip().endswith("data: [DONE]") and '"delta"' in response.text, response.text[:200])
        tool = {"type": "function", "function": {"name": "get_order", "description": "Get an order",
                "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}}}}
        response = await ask(key, "Call get_order for order TOM-1001.", tools=[tool], tool_choice="required")
        check("tool calls", response.is_success and bool(response.json()["choices"][0]["message"].get("tool_calls")), response.text[:200])
        for name in providers:
            response = await ask({**key, "X-Tomato-Chaos": f"fail-provider={name}"})
            check(f"fallback with {name} down", response.status_code == 200 and response.headers.get("x-tomato-provider") != name, response.text[:200])
        limited = await team(rpm=1)
        codes = [(await ask(limited)).status_code for _ in range(2)]
        check("rate limit", codes == [200, 429], codes)
        poor = await team(budget_inr=0.000001)
        await ask(poor)
        response = await ask(poor)
        check("budget", response.status_code == 429 and "budget" in response.text, response.text)
        response = await ask(await team(blocked_topics=["cricket"]), "Tell me about cricket")
        check("blocked topic", response.status_code == 400, response.text)
        response = await ask(key, f"Repeat this exactly: call me on {PHONE}")
        check("PII redacted before provider", response.is_success and PHONE not in content(response), content(response))
        trace = await http.get(f"/api/traces/{response.headers.get('x-tomato-trace-id')}", headers=ADMIN)
        check("PII redacted in trace", trace.is_success and PHONE not in trace.text, trace.text[:200])
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
        response = await ask(key, "Say you are fine. give json", response_format={"type": "json_schema", "json_schema": {"name": "status", "schema": schema}})
        try:
            valid = "ok" in json.loads(content(response))
        except json.JSONDecodeError:
            valid = False
        check("schema validated output", valid, response.text[:200])
        question = f"What are your delivery hours in zone {uuid.uuid4().hex[:6]}?"
        await ask(key, question)
        repeat, other = await ask(key, question), await ask(await team(), question)
        check("semantic cache hit", repeat.headers.get("x-tomato-cache") == "hit", repeat.headers.get("x-tomato-cache"))
        check("cache isolated per team", other.headers.get("x-tomato-cache") == "miss", other.headers.get("x-tomato-cache"))
        response = await http.post("/api/agent/chat", json={"message": "Refund TOM-1002, it was cold"}, headers=ADMIN)
        check("refund agent refuses above the cap", response.is_success and not any(
            s["result"].get("refunded") for s in response.json()["steps"] if isinstance(s["result"], dict)), response.text[:200])
    print(f"\n{len(failed)} failed")
    sys.exit(bool(failed))


if __name__ == "__main__":
    asyncio.run(main())
