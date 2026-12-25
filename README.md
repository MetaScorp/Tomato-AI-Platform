# Tomato AI Platform
An OpenAI-compatible LLM gateway with provider routing, usage limits, semantic caching and tracing, plus a refund-resolution agent built on it.

## Features

- OpenAI-compatible chat completions with streaming and tool calls
- Cheapest, fastest and quality routing with retries, fallback and circuit breaker
- Per-key rate limits and per-team monthly token and ₹ budgets
- Redaction of personal data, blocked topics and JSON-schema validation
- Per-team semantic cache on pgvector
- Request tracing through Redis Streams
- A/B routing and shadow traffic
- Versioned prompts and model evaluations
- Refund-resolution agent built on the gateway

## Status

The API routes are implemented; the application entry point is not yet added.

## Project structure

| Path | Contents |
| --- | --- |
| `tomato/config.py` | Environment configuration and model catalog |
| `tomato/db.py` | PostgreSQL and Redis clients |
| `tomato/schema.sql` | Database schema and demo orders |
| `tomato/providers.py` | Routing, retries, fallback, circuit breaker |
| `tomato/limits.py` | Rate limits and budgets |
| `tomato/guard.py` | Redaction, blocked topics, schema validation |
| `tomato/cache.py` | Semantic cache |
| `tomato/traces.py` | Trace queue and writer |
| `tomato/gateway.py` | OpenAI-compatible API |
| `tomato/auth.py` | API keys and admin token |
| `tomato/prompts.py` | Prompt registry lookup and rendering |
| `tomato/control.py` | Admin API |
| `tomato/evals.py` | Evaluation runner |
| `tomato/agent.py` | Refund agent |
| `ARCHITECTURE.md` | Diagram, data model, trade-offs |
| `docs/` | Engineering log, prompt log |

Design details are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Setup

Requires Python 3.13, PostgreSQL with pgvector, Redis and at least one provider API key.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```
