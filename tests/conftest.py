import json
import os
import subprocess
import sys
import time

import httpx
import pytest

GATEWAY, MOCK = "http://127.0.0.1:8765", "http://127.0.0.1:8766"
ADMIN = {"Authorization": "Bearer test-admin"}


def serve(target, port, env):
    return subprocess.Popen([sys.executable, "-m", "uvicorn", target, "--port", str(port), "--log-level", "warning"], env=env)


@pytest.fixture(scope="session")
def server():
    providers = {name: {"base_url": f"{MOCK}/{name}", "key": "mock"} for name in ("alpha", "beta")}
    models = [
        {"provider": "alpha", "model": "alpha-small", "input": 1, "output": 1, "quality": 1, "latency": 100},
        {"provider": "beta", "model": "beta-large", "input": 5, "output": 5, "quality": 9, "latency": 900},
    ]
    env = {
        **os.environ, "PROVIDERS": json.dumps(providers), "MODELS": json.dumps(models), "EMBED_PROVIDER": "alpha",
        "ADMIN_TOKEN": "test-admin", "EVAL_HOOKS": "1", "GATEWAY_URL": GATEWAY, "BREAKER_THRESHOLD": "100", "MOCK_DELAY": "0.05",
    }
    mock = serve("tests.mock_provider:app", 8766, env)
    processes = [mock]
    try:
        key = None
        for _ in range(100):
            time.sleep(0.2)
            try:
                if len(processes) == 1:
                    app = serve("app:app", 8765, env)
                    processes.append(app)
                key = httpx.post(f"{GATEWAY}/api/eval/team", headers=ADMIN).json()["api_key"]
                break
            except httpx.TransportError:
                continue
        assert key, "server did not start"
        processes[1].terminate()
        processes[1].wait()
        processes[1] = serve("app:app", 8765, {**env, "AGENT_API_KEY": key})
        for _ in range(100):
            time.sleep(0.2)
            try:
                httpx.get(f"{GATEWAY}/v1/models")
                break
            except httpx.TransportError:
                continue
        yield GATEWAY
    finally:
        for process in processes:
            process.terminate()


@pytest.fixture
def api(server):
    with httpx.Client(base_url=server, timeout=30) as client:
        yield client


@pytest.fixture
def team(api):
    def create(**options):
        key = api.post("/api/eval/team", json=options, headers=ADMIN).json()["api_key"]
        return {"Authorization": f"Bearer {key}"}

    return create
