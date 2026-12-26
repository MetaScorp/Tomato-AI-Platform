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
- Admin UI and MCP server
- Outage drill and spend forecast
- Per-request flight recorder on the dashboard

## Project structure

| Path | Contents |
| --- | --- |
| `app.py` | Single-process application |
| `services/` | Separate entry points for each web service |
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
| `tomato/mcp.py` | MCP server |
| `tomato/static/` | Admin UI |
| `tomato/worker.py` | Background worker |
| `tomato/seed.py` | Demo data and agent key |
| `tests/` | pytest suite with mock providers |
| `loadtest/` | Load test and recorded results, acceptance check |
| `deploy/` | Nginx configuration |
| `docker-compose.yml` | Local multi-service setup |
| `vercel.json` | Vercel services |
| `ARCHITECTURE.md` | Diagram, data model, trade-offs |
| `docs/` | Engineering log, prompt log |

Design details are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Setup

Requires Python 3.13, PostgreSQL with pgvector, Redis and at least one provider API key.

### Local

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt pytest

docker run -d --name tomato-db -p 5432:5432 -e POSTGRES_PASSWORD=postgres pgvector/pgvector:pg16
docker run -d --name tomato-redis -p 6379:6379 redis:7-alpine

cp .env.example .env
```

Set these values in `.env`, plus `OPENAI_API_KEY` if you use OpenAI:

```bash
DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/postgres
REDIS_URL=redis://127.0.0.1:6379/0
ADMIN_TOKEN=local-admin
GROQ_API_KEY=your-groq-key
GEMINI_API_KEY=your-gemini-key
GATEWAY_URL=http://localhost:8000
```

Seed the database, then copy the printed `AGENT_API_KEY=...` line into `.env`:

```bash
set -a; source .env; set +a
python -m tomato.seed
```

Start the application:

```bash
set -a; source .env; set +a
uvicorn app:app --port 8000
```

The Admin UI is at http://localhost:8000 and the API reference at http://localhost:8000/docs.

### Docker Compose

Copy `.env.example` to `.env` and set the provider keys and `ADMIN_TOKEN`.

```bash
docker compose up -d --build
docker compose run --rm control python -m tomato.seed
```

Add the printed `AGENT_API_KEY` to `.env` and run `docker compose up -d` again.

The Admin UI and API are served through Nginx at http://localhost:8000.

### Vercel

1. Import the repository; `vercel.json` defines the gateway, control and agent services.
2. Attach PostgreSQL (with pgvector) and Redis.
3. Set `ADMIN_TOKEN`, the provider keys and `GATEWAY_URL`.
4. Deploy, then run `python -m tomato.seed` against the deployed database.
5. Set `AGENT_API_KEY` to the printed key and redeploy.

## Tests

The pytest suite starts the application against mock providers. It needs PostgreSQL and Redis (`DATABASE_URL`, `REDIS_URL`) and uses ports 8765 and 8766.

```bash
python -m pytest
```

The acceptance check runs against a running deployment with `EVAL_HOOKS=1`:

```bash
GATEWAY_URL=http://localhost:8000 ADMIN_TOKEN=local-admin python loadtest/acceptance.py
```

Load test (results in `loadtest/results.txt`):

```bash
ADMIN_TOKEN=local-admin python loadtest/run.py 1000
```
