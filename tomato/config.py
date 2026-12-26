import json
import os
import re

DATABASE_URL = re.sub(
    r"(?<=[?&])channel_binding=[^&]*&?", "", os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL", "")
).rstrip("?&")
REDIS_URL = os.getenv("REDIS_URL") or os.getenv("KV_URL", "redis://localhost:6379/0")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
EVAL_HOOKS = os.getenv("EVAL_HOOKS") == "1"
HOOK_BUDGET_INR = float(os.getenv("HOOK_BUDGET_INR", "50"))
USD_INR = float(os.getenv("USD_INR", "90"))
TIMEOUT = float(os.getenv("PROVIDER_TIMEOUT", "30"))
RETRIES = int(os.getenv("PROVIDER_RETRIES", "1"))
BREAKER_THRESHOLD = int(os.getenv("BREAKER_THRESHOLD", "3"))
BREAKER_COOLDOWN = int(os.getenv("BREAKER_COOLDOWN", "30"))
INLINE_WORKER = os.getenv("INLINE_WORKER", "1") == "1"
GATEWAY_URL = os.getenv("GATEWAY_URL") or (
    f"https://{os.environ['VERCEL_PROJECT_PRODUCTION_URL']}"
    if os.getenv("VERCEL_PROJECT_PRODUCTION_URL")
    else "http://localhost:8000"
)
AGENT_API_KEY = os.getenv("AGENT_API_KEY", "")

DEFAULT_PROVIDERS = {
    "groq": {"base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "key_env": "GEMINI_API_KEY"},
    "openai": {"base_url": "https://api.openai.com/v1", "key_env": "OPENAI_API_KEY"},
}
DEFAULT_MODELS = [
    {"provider": "groq", "model": "openai/gpt-oss-20b", "input": 0.17, "output": 0.36, "quality": 50, "latency": 400},
    {"provider": "groq", "model": "openai/gpt-oss-120b", "input": 0.33, "output": 0.71, "quality": 60, "latency": 700},
    {"provider": "gemini", "model": "gemini-3.5-flash-lite", "input": 0.30, "output": 2.50, "quality": 55, "latency": 900},
    {"provider": "gemini", "model": "gemini-3.8-flash", "input": 0.75, "output": 3.75, "quality": 80, "latency": 1500},
    {"provider": "openai", "model": "gpt-4.1-mini", "input": 0.40, "output": 1.60, "quality": 65, "latency": 1000},
]

PROVIDERS = {
    name: {**p, "key": os.getenv(p.get("key_env", ""), p.get("key", ""))}
    for name, p in json.loads(os.getenv("PROVIDERS") or json.dumps(DEFAULT_PROVIDERS)).items()
}
PROVIDERS = {name: p for name, p in PROVIDERS.items() if p["key"]}
MODELS = [m for m in json.loads(os.getenv("MODELS") or json.dumps(DEFAULT_MODELS)) if m["provider"] in PROVIDERS]

EMBED_PROVIDER = os.getenv("EMBED_PROVIDER", "gemini")
EMBED_MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-2")
EMBED_DIM = 768
