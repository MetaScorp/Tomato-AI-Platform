# Architecture

Tomato is a multi-tenant LLM platform that gives product teams one OpenAI-compatible API over several providers.

## Overview

```mermaid
flowchart LR
    App[Teams] --> Edge
    Edge --> Gateway
    Edge --> Agent[Refund agent]
    Edge --> Control[Control plane, UI, MCP]
    Agent -- HTTP only --> Gateway
    Gateway --> Providers[Groq / Gemini / OpenAI]
    Gateway -- trace stream --> Redis[(Redis)]
    Redis --> Writer[Trace writer] --> Postgres[(Postgres + pgvector)]
    Control -- eval jobs --> Redis --> Evals[Eval runner]
    Evals -- HTTP only --> Gateway
    Gateway --> Postgres
    Control --> Postgres
```

## Request pipeline

`POST /v1/chat/completions` is handled by `tomato/gateway.py`:

1. Resolve the team from the Bearer key.
2. Apply a registry prompt, if one is referenced, and redact personal data.
3. Admit the request against the rate limit and budgets in one Redis script, reserving its estimated cost.
4. Check the team's blocked topics.
5. Look up the semantic cache.
6. Route to a provider by policy, with retries, circuit breaker and fallback.
7. Validate structured output, with one repair retry.
8. Charge actual usage, release the reservation and queue the trace.

A/B routing and shadow traffic are per-team settings. The A/B split chooses the model when the request does not name a configured one. Shadow calls run after the response and are stored as separate traces.

## Data stores

**PostgreSQL** (`tomato/schema.sql`, applied when the connection pool is first created) holds teams, keys, prompts, evaluation datasets and runs, traces, the semantic cache and the demo orders. pgvector provides the similarity search.

**Redis** holds circuit breaker state and model latency averages, rate-limit windows and monthly usage counters, budget reservations, the trace stream and the evaluation job stream.

## Data model

```mermaid
erDiagram
    teams ||--o{ keys : owns
    teams ||--o{ cache : "scopes"
    teams ||--o{ traces : produces
    prompts ||--o| live_prompts : "promoted as"
    datasets ||--o{ runs : "evaluated in"
```

| Table | Main columns | Notes |
| --- | --- | --- |
| `teams` | name, policy, routes, rpm, token_budget, budget_inr, blocked_topics, cache_threshold, cache_ttl, ab, shadow | All per-team settings |
| `keys` | team_id, hash, prefix, revoked | Foreign key to `teams`, deleted with the team |
| `prompts` | name, version, template | Primary key (name, version) |
| `live_prompts` | name, version | Promoted version of each prompt |
| `datasets` | name, cases | Evaluation cases as JSON |
| `runs` | id, config, status, results | Evaluation runs; the dataset is named in `config` |
| `cache` | team_id, context, embedding (768), response, expires_at | Indexed on (team_id, context) |
| `traces` | id, ts, team_id, provider, model, status, tokens, cost_inr, latency_ms, attempts, shadow_of, session, decision, request, response | Indexed on ts |
| `orders` | id, customer_id, item, amount, status, delivered_at, refunded | Demo data for the refund agent |

Only `keys.team_id` is enforced as a foreign key; the other relationships are by value.

| Redis key | Contents |
| --- | --- |
| `latency` | average latency per model |
| `breaker:failures:*`, `breaker:open:*` | circuit breaker state |
| `breaker:probe:*` | half-open probe |
| `rpm:<key>` | request window per key |
| `usage:<team>:<YYYY-MM>` | monthly tokens and INR |
| `holds:<team>` | budget reservations |
| `traces` | trace stream |
| `evals` | evaluation job stream |

## Configuration

`tomato/config.py` reads all settings from environment variables. Providers and the model catalog (price, quality and latency per model) have defaults that can be replaced with the `PROVIDERS` and `MODELS` JSON variables. A provider is enabled only when its API key is set.

## Providers and routing

`tomato/providers.py` calls each provider through its OpenAI-compatible endpoint. Policies are `cheapest`, `fastest` and `quality`. Retryable errors are retried with exponential backoff and count towards a per-provider circuit breaker, which admits a single probe request when half-open. A provider can be failed for one request through the chaos set. Gemini thought signatures are kept in Gemini history and removed for other providers; tool history from another provider is signed with a placeholder before it is sent to Gemini.

A stream is committed to a provider only when its first output arrives. Failures before that fall back; failures after it are returned to the client.

## Limits and budgets

Requests per minute are limited per key with a sliding window. Token and INR budgets are per team and per calendar month (UTC). A Lua script checks all limits and reserves the estimated cost atomically; the reservation is replaced by actual usage when the request ends.

## Guardrails

`tomato/guard.py` redacts email addresses, PAN, Indian phone numbers and Aadhaar numbers, including numbers written in Devanagari digits and phone numbers spelled out in English or Hindi. Blocked topics are matched as whole words. Structured output is validated against the requested JSON schema.

Redaction covers every text field sent upstream, including tool-call arguments.

## Semantic cache

Entries are isolated per team and matched on the embedding of the last user message. Model, parameters, earlier messages, routing policy, numbers and negations must match exactly. Similarity threshold and TTL are team settings. Requests with tools are not cached, nor are redacted or chaos requests.

## Tracing

Traces are queued on a Redis Stream and written to PostgreSQL in batches, keeping database writes off the request path. Every outcome is traced, including rejected requests, with the routing decision behind it.

## Control plane

`tomato/control.py` serves the admin API under `/api`: teams, keys, prompts, datasets, evaluation runs, statistics and traces. All of it requires the admin token. The hooks under `/api/eval` are mounted only when `EVAL_HOOKS=1`. They take no token, and the budget of a team they create is capped at `HOOK_BUDGET_INR`.

Evaluation runs call the gateway over HTTP with a short-lived key for the `eval-runner` team, so they are redacted, traced and charged like other traffic.

## Refund agent

`tomato/agent.py` calls models only through the gateway. Its tools list and read the customer's orders and issue refunds. The refund policy is enforced in SQL: delivered, within 7 days, at most ₹2000 and not already refunded.

## Admin UI and MCP

The UI is a single page served at `/` that uses the admin API. The MCP server at `POST /mcp` exposes `spend_by_team`, `platform_stats` and `explain_request` behind the admin token.

## Processes

| Service | Docker Compose | Vercel |
| --- | --- | --- |
| Edge router | `edge` | `vercel.json` rewrites |
| Gateway | `gateway` | `gateway` service |
| Control plane, UI, MCP | `control` | `control` service |
| Refund agent | `agent` | `agent` service |
| Trace writer | `trace-writer` | runs after each response |
| Eval runner | `eval-runner` | runs after the request that starts it |

Deleting `vercel.json` deploys the same code as one app from `app.py`.

For always-on workers on Vercel, add Daemons to `vercel.json` and set `INLINE_WORKER=0`:

```json
"daemons": {
  "trace-writer": { "root": ".", "entrypoint": "Dockerfile", "command": ["python", "-m", "tomato.worker", "traces"], "instances": { "iad1": 1 } },
  "eval-runner": { "root": ".", "entrypoint": "Dockerfile", "command": ["python", "-m", "tomato.worker", "evals"], "instances": { "iad1": 1 } }
}
```

## Request headers

| Header | Purpose |
| --- | --- |
| `Authorization: Bearer <key>` | team API key |
| `X-Tomato-Chaos: fail-provider=<name>` | fail a provider for one request |
| `X-Tomato-Route` | route name, matched against the team's `routes` setting |
| `X-Tomato-Session` | group the traces of one agent run |
| `X-Tomato-Trace-Id` (response) | look up the trace |

API reference: `/docs`. Checks: `python -m pytest`, `python loadtest/acceptance.py`, `python loadtest/run.py`.

## Trade-offs

| Decision | Benefit | Cost |
| --- | --- | --- |
| PostgreSQL with pgvector for all persistent data | One datastore to run | A large `traces` table may need partitioning |
| No provider switch once a stream has produced output | A reply never mixes two models | A later failure reaches the client |
| Estimated cost reserved at admission | Parallel requests cannot all pass a nearly spent budget | The estimate can differ from the actual cost |
| Pattern and keyword guardrails | Fast and predictable | Can miss cases or match too much |
| Strict matching in the semantic cache | Fewer wrong answers | Lower hit rate |
| Traces written asynchronously | No database write on the request path | Traces appear shortly after the request |
| Structured output and topic-filtered replies are buffered before streaming | The whole reply is checked first | No token-by-token delivery for these requests |
| Inline background processing by default | Runs without a worker process | Weaker lifecycle guarantees than a dedicated worker |
| Separate gateway, control plane and agent services | Admin and agent work stays off the gateway | More processes and two routing configurations to maintain |
