# Engineering Log

Decisions and technical changes, in commit order.

## 2026-12-25: Add configuration, database layer and schema

### ADR-0001: PostgreSQL with pgvector as the only database

**Context.** The platform needs relational data (teams, keys, prompts, evaluations, traces) and vector search for the semantic cache.

**Options considered.** PostgreSQL alone; separate relational and vector databases; PostgreSQL with pgvector.

**Decision.** PostgreSQL with the pgvector extension, with the schema applied on first connection under an advisory lock.

**Consequences.** One datastore to run and back up. A large trace table may later need partitioning.

Configuration is read from environment variables, with a default model catalog that can be replaced through `PROVIDERS` and `MODELS`.

## 2026-12-25: Add provider routing with retries, fallback and circuit breaker

### ADR-0002: Routing kept separate from the request handlers

**Context.** Providers differ in cost, latency, quality and availability.

**Decision.** A routing module with `cheapest`, `fastest` and `quality` policies, exponential-backoff retries, a per-provider circuit breaker and fallback. A stream is not moved to another provider once it has started. Gemini thought signatures are removed before requests to other providers.

**Consequences.** Handlers do not depend on provider HTTP details. Routing depends on the accuracy of catalog prices and latencies.

## 2026-12-25: Add per-key rate limiting and team budgets

### ADR-0003: Redis for rate limits and usage counters

**Context.** Concurrent requests must share rate-limit and budget state.

**Decision.** A per-key sliding window in a sorted set for requests per minute, and per-team monthly token and INR counters.

**Consequences.** Redis becomes a runtime dependency. Budgets are checked before a request and charged after it.

## 2026-12-25: Add PII redaction, blocked topics and schema validation

### ADR-0004: Guardrails in one module

**Context.** Personal data and blocked topics have to be handled the same way for every team.

**Decision.** Pattern-based redaction of email, PAN, phone and Aadhaar (Devanagari digits included), whole-word topic matching and JSON-schema validation, kept as separate functions.

**Consequences.** Regular expressions and keywords can miss cases or match too much.

## 2026-12-25: Add per-team semantic cache on pgvector

### ADR-0005: Conservative, per-team semantic cache

**Context.** Repeated questions add cost and latency, but a loose match can return a wrong answer or leak across teams.

**Decision.** pgvector lookup scoped to the team. Parameters, earlier messages, policy, numbers and negations must match exactly; requests with tools are skipped. Threshold and TTL are team settings.

**Consequences.** Correctness is favoured over hit rate.

## 2026-12-25: Add asynchronous trace pipeline over Redis Streams

### ADR-0006: Traces written asynchronously through Redis Streams

**Context.** Every request should be observable without adding a database write to its latency.

**Decision.** Traces are appended to a capped stream and inserted into PostgreSQL in batches by a consumer group; unacknowledged entries are reclaimed.

**Consequences.** Traces appear shortly after the request. Inserts ignore duplicates.

## 2026-12-25: Add OpenAI-compatible chat completions gateway

### ADR-0007: OpenAI-compatible gateway

**Context.** Teams should not maintain a separate integration for each provider.

**Decision.** One `/v1/chat/completions` endpoint with streaming, tool calls, registry prompts, structured output with one repair retry, per-team A/B routing and shadow traffic.

**Consequences.** Existing OpenAI clients work unchanged. Provider-specific behaviour needs its own handling.

A request with no messages is rejected with a 400 error.

### ADR-0008: API keys stored as SHA-256 hashes

**Context.** Teams share one gateway and must be isolated from each other and from admin routes.

**Decision.** Random keys shown once at creation, stored as hashes, revocable. The team is derived only from the key. Admin routes use a separate token compared in constant time.

### ADR-0009: Usage is charged when a stream ends, however it ends

**Context.** A client can disconnect while the provider is still generating.

**Decision.** The relay charges usage and writes the trace in a shielded cleanup block, estimating tokens when the provider sends none.

**Consequences.** Disconnected requests still count against the budget.

## 2026-12-25: Simplify candidate ordering and tidy upstream error statuses

Candidate ordering is now a single sort: policy order with the requested model first. Upstream errors are reported as 400, 422, 429 or 504 where those apply, and 502 otherwise. Fixed a duplicate `status` argument when a rejected request was traced.

## 2026-12-25: Add control plane API, prompt registry, evals and test hooks

### ADR-0010: Immutable prompt versions and background evaluations

**Context.** Prompt edits change behaviour without a code deployment and need to be compared.

**Decision.** Numbered prompt versions with explicit promotion. Evaluation runs score versions across models for accuracy, latency and INR cost, in the background.

**Consequences.** Result quality depends on the dataset and scoring method.

The `/api/eval` hooks are mounted only when `EVAL_HOOKS=1` and require the admin token.

## 2026-12-25: Add refund resolution agent running through the gateway

### ADR-0011: Refund agent built on the gateway

**Context.** Teams need an example of a tool-using agent that does not bypass governance.

**Decision.** Model calls go only through the gateway. Three tools over a mock orders table; refund rules and single execution are enforced by one SQL update.

**Consequences.** Demonstrates routing and tracing end to end. It is not a payment integration.

## 2026-12-25: Add admin UI, dashboard and MCP server

### ADR-0012: MCP server for operations

**Context.** Operators need structured access to spend and platform statistics.

**Decision.** A JSON-RPC endpoint at `POST /mcp` behind the admin token, reusing the control-plane queries.

### ADR-0013: Single-page admin UI

**Context.** Teams, keys, budgets, prompts, evaluations and traces need one place to be managed.

**Decision.** A static page that uses only the admin API.

**Consequences.** No build step or separate frontend service.

Added `app.py`, which mounts the gateway, control plane, agent and MCP server in one application.

## 2026-12-25: Add worker, seed script and multi-service compose setup

### ADR-0014: Separate processes for gateway, control plane and worker

**Context.** Admin and background work should not slow live traffic.

**Options considered.** Single application; fully distributed microservices; a few services with clear boundaries.

**Decision.** `services/` holds one entry point per web service, and `tomato.worker` consumes traces and evaluation jobs.

**Consequences.** Clear separation without many small services. More processes to deploy.

### ADR-0015: Inline or dedicated background processing

**Context.** Not every deployment target can run a long-lived worker.

**Decision.** `INLINE_WORKER=1` processes traces and evaluations inside the web process; Compose sets it to `0` and runs the worker.

**Consequences.** Inline processing has weaker lifecycle guarantees than a dedicated worker.

## 2026-12-25: Add integration tests with mock providers

### ADR-0016: Tests against mock providers

**Context.** Live APIs cost money and are not deterministic.

**Decision.** pytest starts the application with a mock provider server and covers routing, streaming, fallback, limits, budgets, redaction, schema repair, cache isolation, evaluations, agent, MCP, empty requests and hook authorization.

**Consequences.** Behaviour against real providers is checked separately.

## 2026-12-25: Fix off-by-one that rejected the last allowed request per minute

Fixed an off-by-one in the rate limiter: the request that filled the window was rejected, so a limit of N allowed only N-1.

## 2026-12-25: Redact phone numbers written with a space or hyphen

Phone numbers written as two groups of five digits, separated by a space or hyphen, are now redacted.

## 2026-12-25: Reduce gateway overhead on the hot path

Reduced gateway overhead: latency averaging and breaker reset run in one Redis pipeline, caching is skipped when the TTL is zero, embedding time is excluded from the overhead figure, the database pool and HTTP keep-alive limits were raised, and `uvicorn[standard]` and `hiredis` were added.

## 2026-12-25: Add load test for concurrent streams with results

Added a load test for 50 concurrent streams that reports gateway overhead without provider time. On a 2 vCPU machine with a 300 ms mock provider, p95 was 113.3 ms with the cache on and 91.3 ms with it off, above the 50 ms target.

## 2026-12-25: Handle invalid JSON schemas without a server error

An invalid JSON schema in a request now produces a validation error instead of a server error.

## 2026-12-25: Fix startup crash when PROVIDERS and MODELS are unset

Empty `PROVIDERS` or `MODELS` variables now fall back to the defaults instead of crashing at startup.

## 2026-12-25: Admit requests atomically, trace every outcome and add half-open breaker probes

### ADR-0017: Atomic admission with cost reservation

**Context.** Checking a budget and charging it separately let concurrent requests overspend.

**Decision.** A Lua script checks the rate limit and budgets and reserves the estimated cost in one step. Actual usage replaces the reservation; rejected and cached requests release it; abandoned reservations expire after 120 seconds.

**Consequences.** Parallel requests cannot all pass a nearly exhausted budget. The estimate can differ from the billed amount.

### ADR-0018: Request headers for testing and correlation

**Context.** Failure testing and multi-step agent debugging need per-request control and trace lookup.

**Decision.** `X-Tomato-Chaos`, `X-Tomato-Route` and `X-Tomato-Session` on requests; `X-Tomato-Trace-Id` on responses.

Every outcome is now traced, including rejections, with the decisions taken. The breaker admits one probe when half-open. Streams for teams with blocked topics are buffered so the output can be checked.

## 2026-12-25: Redact spoken phone numbers and add eval match modes

Phone numbers spelled out in English or Hindi words are redacted. Evaluation cases can use `word` (default), `exact` or `regex` matching.

## 2026-12-26: Add outage drill, spend forecast, trace explain tool and capped test teams

Added an outage drill that fails each provider in turn, a month-end spend forecast, the `explain_request` MCP tool, a session ID for agent runs and a default budget for teams created by the test hooks.

## 2026-12-26: Add flight recorder and live provider status to the dashboard

The dashboard shows provider breaker state, spend by team, the outage drill and a step-by-step view of each request.

## 2026-12-26: Cover budget races, rejection traces, breaker and outage drill

Added tests for parallel budget admission, rejection traces, streamed topic policy, spoken Hindi numbers, the circuit breaker and the outage drill.

## 2026-12-26: Add acceptance check that runs against any deployment

Added `loadtest/acceptance.py`, which checks the main behaviours of any running deployment.

## 2026-12-26: Show only the top spenders on the dashboard

The dashboard spend chart shows the top eight teams.

## 2026-12-26: Test shadow traffic and A/B reporting

Added a test for A/B routing and shadow comparison reporting.

## 2026-12-26: Update load test results after repeated runs

Repeated load test runs with the cache on gave p50 26-37 ms and p95 138-308 ms.

## 2026-12-26: Fix Gemini fallback mid tool loop, redact every outbound field and fail over before the first token

Three fixes:

- Falling back to Gemini in the middle of a tool loop failed on tool calls without a thought signature; such history is now signed with a placeholder.
- Redaction now covers every outbound text field, including tool-call arguments.
- A stream now falls back if it fails before the first output. After that, the upstream is read to the end even if the client disconnects, so provider usage is recorded.

## 2026-12-26: Run evals through the gateway and keep trace enqueue off the request path

Evaluations now call the gateway with a temporary key, so they are redacted, traced and charged. Trace enqueue runs in a background task, and Redis connections have connect and read timeouts.

## 2026-12-26: Split agent, trace writer and eval runner into their own services

### ADR-0019: Edge routing per environment

**Context.** Separate services need one external URL.

**Decision.** Nginx in Docker Compose and rewrites in `vercel.json` on Vercel.

**Consequences.** The two configurations have to be kept in step.

The refund agent, trace writer and eval runner each became their own service. The gateway runs two workers in Compose.

## 2026-12-26: Cover foreign tool history, disconnects, early stream failures and eval traffic

Added tests for foreign tool history, client disconnects, early stream failures, outbound redaction and evaluation traffic.

## 2026-12-26: Cut proxy overhead by sharding upstream pools and installing sniffio

Upstream requests are spread over eight HTTP connection pools to reduce proxy overhead, and `sniffio` was added as a dependency.

## 2026-12-26: Serialise trace drains so reads never miss an in-flight batch

Trace drains are serialised with a lock, so a read cannot miss a batch that is still being written.

## 2026-12-26: Warm up the load test, vary mock latency and record results

The load test now warms up first and the mock provider can vary its latency. Gateway overhead against the mock provider over three runs each:

| Provider latency | p50 | p95 |
| --- | --- | --- |
| 1 s ± 80% | 4.6-5.0 ms | 10-15 ms |
| fixed 0.3 s | 17-29 ms | 44-73 ms |

The 50 ms p95 target was met with varied latency, and in one of three runs with fixed latency, where all requests arrive in lockstep.

## 2026-12-26: Drop channel_binding from Postgres URLs that asyncpg cannot parse

`channel_binding` is removed from PostgreSQL URLs, which asyncpg cannot parse.
