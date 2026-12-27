# Tomato AI Platform
An OpenAI-compatible LLM gateway with provider routing, usage limits, semantic caching and tracing, plus a refund-resolution agent built on it.

**Contents:** [Features](#features) · [Setup](#setup) · [Tests](#tests) · [.env.example](#envexample) · [Test logins](#test-logins) · [API](#api) · [Feature status](#feature-status) · [AI usage log](#ai-usage-log)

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

## Configuration

### .env.example

```bash
DATABASE_URL=postgresql://user:password@host/db
REDIS_URL=rediss://default:password@host:6379
ADMIN_TOKEN=change-me
GROQ_API_KEY=
GEMINI_API_KEY=
OPENAI_API_KEY=
EVAL_HOOKS=1
USD_INR=90
GATEWAY_URL=https://your-app.vercel.app
AGENT_API_KEY=
```

### Variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `DATABASE_URL` (or `POSTGRES_URL`) | PostgreSQL connection string | none |
| `REDIS_URL` (or `KV_URL`) | Redis connection string | `redis://localhost:6379/0` |
| `ADMIN_TOKEN` | Token for the Admin UI and admin routes | none |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY` | Provider keys; OpenAI is optional | none |
| `GATEWAY_URL` | Gateway base URL used by the agent, evaluations and drill | Vercel URL or `http://localhost:8000` |
| `AGENT_API_KEY` | Agent's gateway key, printed by the seed script | none |
| `EVAL_HOOKS` | `1` mounts the `/api/eval` hooks | off |
| `HOOK_BUDGET_INR` | Budget for teams created by the hooks and the drill | `50` |
| `USD_INR` | Conversion rate | `90` |
| `PROVIDER_TIMEOUT` / `PROVIDER_RETRIES` | Upstream timeout in seconds / retries | `30` / `1` |
| `BREAKER_THRESHOLD` / `BREAKER_COOLDOWN` | Failures to open the breaker / seconds open | `3` / `30` |
| `INLINE_WORKER` | `1` processes traces and evaluations in the web process | `1` |
| `EMBED_PROVIDER` / `EMBED_MODEL` | Embeddings for the semantic cache | `gemini` / `gemini-embedding-2` |
| `PROVIDERS` / `MODELS` | JSON overrides for providers and the model catalog | built-in |

The semantic cache is active only when the embedding provider has a key.

## Test logins

The application uses tokens and API keys instead of user accounts.

| Credential | Local value | Used for |
| --- | --- | --- |
| Admin token | `local-admin` (`ADMIN_TOKEN`) | Admin UI and admin routes |
| Team API key | returned by `POST /api/eval/team` | `/v1/chat/completions` |
| Agent key | printed by `python -m tomato.seed` | Agent calls to the gateway |

Live demo: https://tomato-ai-rho.vercel.app

| Credential | Demo value | Used for |
| --- | --- | --- |
| Admin token | `348665a7b4107d8d2f22ecba5592d5bbc602db41ef38aab2` | Admin UI and admin routes |

Demo orders for the refund agent:

| Order | Customer | Scenario | Result |
| --- | --- | --- | --- |
| `TOM-1001` | `cust-1` | ₹349, delivered 1 day ago | Refundable |
| `TOM-1002` | `cust-1` | ₹2899 | Refused: above the ₹2000 cap |
| `TOM-1003` | `cust-1` | Out for delivery | Refused: not delivered |
| `TOM-2001` | `cust-2` | Delivered 30 days ago | Refused: older than 7 days |

Each order can be refunded once.

## API

| Endpoint | Description |
| --- | --- |
| `POST /v1/chat/completions` | Chat completions, streaming and tool calls; team key required |
| `GET /v1/models` | Configured models |
| `POST /api/eval/team` | Create a team and key (`EVAL_HOOKS=1`); `budget_inr` is capped at `HOOK_BUDGET_INR`; optional body `{"rpm", "budget_inr", "blocked_topics"}` |
| `GET /api/eval/providers` | Configured providers (`EVAL_HOOKS=1`) |
| `/api/...` | Teams, keys, prompts, datasets, runs, stats, traces, drill; admin token required |
| `POST /api/agent/chat` | Refund agent; admin token required |
| `POST /mcp` | MCP server; admin token required |

| Header | Purpose |
| --- | --- |
| `Authorization: Bearer <key>` | Team API key |
| `X-Tomato-Chaos: fail-provider=<name>` | Fail a provider for one request |
| `X-Tomato-Route` | Route name, matched against the team's `routes` setting |
| `X-Tomato-Session` | Group the requests of one agent run |
| `X-Tomato-Trace-Id` | Response header with the trace ID |

A request with model `auto`, or an unknown model name, is routed by the team's policy.

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer <team-api-key>" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "Hello!"}], "stream": true}'
```

| Where | Tools |
| --- | --- |
| Refund agent | `list_orders`, `get_order`, `issue_refund` |
| MCP server | `spend_by_team`, `platform_stats`, `explain_request` |

## Feature status

| Item | Status | Notes |
| --- | --- | --- |
| M1: Gateway, streaming and tools | Done | Groq and Gemini |
| M2: Routing, fallback, retries and circuit breaker | Done | No provider switch after the first streamed output |
| M3: Token and ₹ budgets, RPM and usage accounting | Done | |
| M4: Semantic cache | Done | Per team, configurable threshold and TTL |
| M5: Guardrails | Done | Keyword-based blocked topics |
| M6: Prompt registry and evaluations | Done | Prompt versions compared across two models |
| M7: Traces and dashboard | Done | On Vercel, traces are written after each response |
| M8: Refund agent | Done | Mock orders database |
| G1: Admin UI | Done | |
| G2: Load test | Partial | 50 concurrent streams against a mock provider, target p95 < 50 ms: 10-15 ms with varied latency, 44-73 ms with fixed latency |
| G3: Shadow traffic | Done | |
| Bonus: MCP server | Done | |
| Bonus: A/B routing | Done | |
| Bonus: Hindi PII | Partial | Devanagari digits and spelled-out phone numbers |

## Real provider verification

| Test | Groq | Gemini |
| --- | :---: | :---: |
| Chat completions | Passed | Passed |
| Streaming (SSE) | Passed | Passed |
| Tool calling | Passed | Passed |
| Usage accounting | Passed | Passed |
| Gateway routing | Passed | Passed |

Fallback was tested by failing providers through the chaos header.

## AI usage log

Claude (Anthropic) was used during development for architecture discussions, debugging suggestions, code review, test cases and documentation. Implementation decisions, code changes and test runs were reviewed and handled by the author.

Prompts are listed by commit in [docs/AI_PROMPT_LOG.md](docs/AI_PROMPT_LOG.md), and design decisions in [docs/ENGINEERING_LOG.md](docs/ENGINEERING_LOG.md).
