import asyncio

from tomato import config, providers
from tests.conftest import MOCK


def test_breaker_opens_then_skips_failing_provider(server, monkeypatch):
    monkeypatch.setattr(config, "BREAKER_THRESHOLD", 1)
    monkeypatch.setattr(config, "RETRIES", 0)
    monkeypatch.setattr(config, "PROVIDERS", {n: {"base_url": f"{MOCK}/{n}", "key": "m"} for n in ("gamma", "delta")})
    models = [{"provider": n, "model": n, "latency": 1} for n in ("gamma", "delta")]
    body = {"messages": [{"role": "user", "content": "break-gamma"}]}

    async def scenario():
        await providers.r.delete("breaker:open:gamma", "breaker:failures:gamma")
        first = (await providers.route(body, models))[2]
        second = (await providers.route(body, models))[2]
        return first[0]["error"], second[0]["error"]

    assert asyncio.run(scenario()) == (429, "circuit_open")
