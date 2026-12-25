import asyncio
import re
import statistics
import time

from . import config, prompts, providers
from .db import execute, fetchrow

STREAM, GROUP = "evals", "runners"


def matches(case, answer):
    expected, answer = case["expected"].strip().lower(), answer.strip().lower()
    mode = case.get("match", "word")
    if mode == "exact":
        return answer.strip(" .!\"'") == expected
    pattern = expected if mode == "regex" else rf"(?<!\w){re.escape(expected)}(?!\w)"
    return bool(re.search(pattern, answer))


async def run_case(model, template, case, limit):
    async with limit:
        started = time.perf_counter()
        try:
            system = prompts.render(template, case.get("variables", {}))
            messages = [{"role": "system", "content": system}, {"role": "user", "content": case["input"]}]
            _, response, _, _ = await providers.route({"messages": messages, "temperature": 0}, [model])
        except (providers.ProviderError, ValueError, KeyError, re.error) as error:
            return {"correct": False, "error": str(error)[:200], "latency": None, "cost": 0}
        answer = response["choices"][0]["message"].get("content") or ""
        usage = response.get("usage") or {}
        prompt = usage.get("prompt_tokens", 0)
        completion = (usage.get("total_tokens") or prompt) - prompt
        return {
            "correct": matches(case, answer),
            "latency": (time.perf_counter() - started) * 1000,
            "cost": providers.cost_inr(model, prompt, completion),
        }


async def run(run_id):
    record = await fetchrow("UPDATE runs SET status = 'running' WHERE id = $1 RETURNING config", run_id)
    if not record:
        return
    spec, results, limit = record["config"], [], asyncio.Semaphore(4)
    try:
        cases = (await fetchrow("SELECT cases FROM datasets WHERE name = $1", spec["dataset"]))["cases"]
        for version in spec["versions"]:
            template = (await prompts.get(spec["prompt"], version))["template"]
            for name in spec["models"]:
                model = next(m for m in config.MODELS if m["model"] == name)
                rows = await asyncio.gather(*(run_case(model, template, c, limit) for c in cases))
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
