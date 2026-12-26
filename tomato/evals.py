import asyncio
import re
import statistics
import time

import httpx

from . import config, providers
from .auth import create_key, digest
from .db import execute, fetchrow
from .providers import client

STREAM, GROUP = "evals", "runners"


def matches(case, answer):
    expected, answer = case["expected"].strip().lower(), answer.strip().lower()
    mode = case.get("match", "word")
    if mode == "exact":
        return answer.strip(" .!\"'") == expected
    pattern = expected if mode == "regex" else rf"(?<!\w){re.escape(expected)}(?!\w)"
    return bool(re.search(pattern, answer))


async def run_case(model, key, spec, version, case, limit):
    async with limit:
        started = time.perf_counter()
        body = {
            "model": model["model"], "temperature": 0,
            "prompt": {"name": spec["prompt"], "version": version, "variables": case.get("variables", {})},
            "messages": [{"role": "user", "content": case["input"]}],
        }
        try:
            response = await client.post(
                f"{config.GATEWAY_URL}/v1/chat/completions", json=body,
                headers={"Authorization": f"Bearer {key}", "X-Tomato-Route": "eval"},
            )
            response.raise_for_status()
            if response.headers["x-tomato-model"] != model["model"]:
                raise ValueError(f"served by {response.headers['x-tomato-model']}")
            data = response.json()
            answer = data["choices"][0]["message"].get("content") or ""
            usage = data.get("usage") or {}
            prompt = usage.get("prompt_tokens", 0)
            completion = (usage.get("total_tokens") or prompt) - prompt
            return {
                "correct": matches(case, answer),
                "latency": (time.perf_counter() - started) * 1000,
                "cost": providers.cost_inr(model, prompt, completion),
            }
        except (httpx.HTTPError, ValueError, KeyError, re.error) as error:
            return {"correct": False, "error": str(error)[:200], "latency": None, "cost": 0}


async def runner_key():
    team = await fetchrow(
        """INSERT INTO teams (name, rpm, cache_ttl) VALUES ('eval-runner', 100000, 0)
        ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id"""
    )
    return await create_key(team["id"])


async def run(run_id):
    record = await fetchrow("UPDATE runs SET status = 'running' WHERE id = $1 RETURNING config", run_id)
    if not record:
        return
    spec, results, limit = record["config"], [], asyncio.Semaphore(4)
    key = await runner_key()
    try:
        cases = (await fetchrow("SELECT cases FROM datasets WHERE name = $1", spec["dataset"]))["cases"]
        for version in spec["versions"]:
            for name in spec["models"]:
                model = next(m for m in config.MODELS if m["model"] == name)
                rows = await asyncio.gather(*(run_case(model, key, spec, version, c, limit) for c in cases))
                latencies = [x["latency"] for x in rows if x["latency"]]
                results.append({
                    "version": version,
                    "model": name,
                    "accuracy": sum(x["correct"] for x in rows) / len(rows),
                    "latency_ms": statistics.mean(latencies) if latencies else None,
                    "cost_inr": sum(x["cost"] for x in rows),
                    "errors": sum("error" in x for x in rows),
                })
                await execute("UPDATE runs SET results = $2 WHERE id = $1", run_id, results)
        await execute("UPDATE runs SET status = 'done' WHERE id = $1", run_id)
    except Exception:
        await execute("UPDATE runs SET status = 'failed' WHERE id = $1", run_id)
        raise
    finally:
        await execute("UPDATE keys SET revoked = true WHERE hash = $1", digest(key))
