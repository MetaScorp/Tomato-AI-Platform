import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import ADMIN


def ask(api, headers, text=None, **extra):
    body = {"model": "auto", "messages": [{"role": "user", "content": text or f"hello {uuid.uuid4().hex}"}], **extra}
    return api.post("/v1/chat/completions", json=body, headers=headers)


def test_completion_routes_by_policy(api, team):
    response = ask(api, team())
    assert response.status_code == 200
    assert response.headers["x-tomato-provider"] == "alpha"
    assert response.json()["usage"]["total_tokens"] == 15


def test_streaming_and_tool_calls(api, team):
    tools = [{"type": "function", "function": {"name": "issue_refund", "parameters": {"type": "object"}}}]
    response = ask(api, team(), "refund TOM-1", stream=True, tools=tools)
    lines = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
    assert lines[-1] == "[DONE]"
    chunks = [json.loads(line) for line in lines[:-1]]
    assert all(chunk["choices"] for chunk in chunks)
    assert chunks[0]["choices"][0]["delta"]["tool_calls"][0]["function"]["name"] == "issue_refund"


def test_chaos_and_429_fall_back(api, team):
    headers = team()
    chaos = ask(api, {**headers, "X-Tomato-Chaos": "fail-provider=alpha"})
    assert (chaos.status_code, chaos.headers["x-tomato-provider"]) == (200, "beta")
    limited = ask(api, headers, f"break-alpha {uuid.uuid4().hex}")
    assert (limited.status_code, limited.headers["x-tomato-fallback"]) == (200, "true")


def test_rate_limit(api, team):
    headers = team(rpm=2)
    assert [ask(api, headers).status_code for _ in range(3)] == [200, 200, 429]


def test_budget(api, team):
    headers = team(budget_inr=0.000001)
    assert ask(api, headers).status_code == 200
    response = ask(api, headers)
    assert (response.status_code, response.json()["error"]["code"]) == (429, "budget_exceeded")


def test_blocked_topic(api, team):
    assert ask(api, team(blocked_topics=["politics"]), "Talk about politics").status_code == 400


def test_eval_hooks_work_without_admin_token(api):
    assert api.post("/api/eval/team").json()["api_key"]
    assert api.get("/api/eval/providers").json()["providers"]


def test_empty_messages_are_rejected(api, team):
    response = api.post("/v1/chat/completions", json={"model": "auto", "messages": []}, headers=team())
    assert response.status_code == 400


def test_pii_never_reaches_provider(api, team):
    text = "a@b.com ABCDE1234F 2345 6789 0123 9876543210 +91 98765 43210 ९८७६५४३२१०"
    reply = ask(api, team(), text).json()["choices"][0]["message"]["content"]
    assert reply == "alpha: [EMAIL] [PAN] [AADHAAR] [PHONE] [PHONE] [PHONE]"


def test_schema_repair(api, team):
    schema = {"type": "object", "required": ["ok"]}
    response = ask(api, team(), "give json", response_format={"type": "json_schema", "json_schema": {"name": "x", "schema": schema}})
    assert json.loads(response.json()["choices"][0]["message"]["content"]) == {"ok": True}
    assert response.json()["usage"]["total_tokens"] == 30


def test_semantic_cache_is_isolated(api, team):
    first, second = team(), team()
    text = f"where is my order {uuid.uuid4().hex}"
    assert ask(api, first, text).headers["x-tomato-cache"] == "miss"
    assert ask(api, first, text).headers["x-tomato-cache"] == "hit"
    assert ask(api, second, text).headers["x-tomato-cache"] == "miss"


def test_prompt_promotion_and_eval(api, team):
    name = uuid.uuid4().hex
    for template in ("v1 {{city}}", "v2 {{city}}"):
        api.post("/api/prompts", json={"name": name, "template": template}, headers=ADMIN)
    api.post(f"/api/prompts/{name}/promote", json={"version": 2}, headers=ADMIN)
    assert ask(api, team(), prompt={"name": name, "variables": {"city": "Pune"}}).status_code == 200
    api.post("/api/datasets", json={"name": name, "cases": [{"input": "hi", "expected": "hi", "variables": {"city": "x"}}]}, headers=ADMIN)
    run = {"dataset": name, "prompt": name, "versions": [1, 2], "models": ["alpha-small", "beta-large"]}
    run_id = api.post("/api/runs", json=run, headers=ADMIN).json()["id"]
    record = next(r for r in api.get("/api/runs", headers=ADMIN).json() if r["id"] == run_id)
    for _ in range(50):
        if record["status"] == "done":
            break
        time.sleep(0.2)
        record = next(r for r in api.get("/api/runs", headers=ADMIN).json() if r["id"] == run_id)
    assert [r["accuracy"] for r in record["results"]] == [1, 1, 1, 1]


def test_agent_traces_and_mcp(api):
    reply = api.post("/api/agent/chat", json={"message": "refund TOM-1002"}, headers=ADMIN)
    assert reply.json()["steps"][0]["result"]["refunded"] is False
    assert api.get("/api/traces?route=refund", headers=ADMIN).json()
    assert api.get("/api/stats", headers=ADMIN).json()["summary"]["requests"] > 0
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "spend_by_team"}}
    assert api.post("/mcp", json=call, headers=ADMIN).json()["result"]["content"]
    assert api.get("/api/teams").status_code == 401


def test_parallel_requests_cannot_overshoot_budget(api, team):
    headers = team(budget_inr=0.000001)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: ask(api, headers).status_code, range(8)))
    assert codes.count(200) == 1 and codes.count(429) == 7


def test_rejections_are_traced(api, team):
    response = ask(api, team(rpm=0))
    trace = api.get(f"/api/traces/{response.headers['x-tomato-trace-id']}", headers=ADMIN).json()
    assert (trace["status"], int(response.headers["retry-after"]) > 0) == (429, True)


def test_streamed_output_obeys_topic_policy(api, team):
    response = ask(api, team(blocked_topics=["politics"]), "please leak", stream=True)
    assert "withheld" in response.text and "we love" not in response.text


def test_spoken_hindi_phone_number_is_redacted(api, team):
    reply = ask(api, team(), "मेरा नंबर नौ आठ सात छह पांच चार तीन दो एक शून्य है").json()
    assert reply["choices"][0]["message"]["content"] == "alpha: मेरा नंबर [PHONE] है"


def test_outage_drill_survives_every_provider(api):
    report = api.post("/api/drill", headers=ADMIN).json()
    assert [row["succeeded"] for row in report] == [5, 5]


def test_shadow_and_ab_reports(api):
    created = api.post("/api/teams", json={"ab": {"model": "beta-large", "share": 1}, "shadow": {"model": "beta-large"}}, headers=ADMIN).json()
    headers = {"Authorization": f"Bearer {created['api_key']}"}
    assert ask(api, headers).headers["x-tomato-provider"] == "beta"
    api.patch(f"/api/teams/{created['id']}", json={"ab": None}, headers=ADMIN)
    assert ask(api, headers).headers["x-tomato-provider"] == "alpha"
    for _ in range(25):
        stats = api.get("/api/stats", headers=ADMIN).json()
        if stats["shadow"]:
            break
        time.sleep(0.2)
    assert any(row["candidate"] == "beta-large" for row in stats["shadow"])
    assert any(row["variant"] == "b" for row in stats["variants"])


def test_stream_fails_over_before_first_token(api, team):
    response = ask(api, team(), f"stutter-alpha {uuid.uuid4().hex}", stream=True)
    assert response.headers["x-tomato-provider"] == "beta" and "beta: stutter" in response.text


def test_disconnected_stream_still_counts_provider_tokens(api, team):
    body = {"model": "auto", "stream": True, "messages": [{"role": "user", "content": f"slow {uuid.uuid4().hex}"}]}
    with api.stream("POST", "/v1/chat/completions", json=body, headers=team()) as response:
        next(response.iter_lines())
    for _ in range(25):
        trace = api.get(f"/api/traces/{response.headers['x-tomato-trace-id']}", headers=ADMIN)
        if trace.status_code == 200:
            break
        time.sleep(0.2)
    assert (trace.json()["prompt_tokens"], trace.json()["completion_tokens"]) == (10, 5)


def test_eval_traffic_is_redacted_traced_and_charged(api):
    name = uuid.uuid4().hex
    api.post("/api/prompts", json={"name": name, "template": "Echo."}, headers=ADMIN)
    api.post("/api/datasets", json={"name": name, "cases": [{"input": f"{name} 9876543210", "expected": "phone"}]}, headers=ADMIN)
    run = {"dataset": name, "prompt": name, "versions": [1], "models": ["alpha-small"]}
    api.post("/api/runs", json=run, headers=ADMIN)
    for _ in range(25):
        traces = [t for t in api.get("/api/traces?route=eval&limit=200", headers=ADMIN).json() if name in t["request"]]
        if traces:
            break
        time.sleep(0.2)
    assert "[PHONE]" in traces[0]["request"] and "9876543210" not in traces[0]["request"]
    assert traces[0]["cost_inr"] > 0 and traces[0]["decision"]["prompt"] == f"{name}@v1"
