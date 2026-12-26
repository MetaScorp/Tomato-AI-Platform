# AI Prompt Log

Prompts given to Claude (Anthropic), listed under the commit they contributed to.

## 2026-12-25: Add configuration, database layer and schema

### PR-01: Architecture and gateway boundaries

**Files:** `tomato/config.py`, `tomato/db.py`

<details>
<summary>Prompt</summary>

Design the overall architecture for Tomato, an internal AI platform serving around 40 product teams through a common interface to multiple LLM providers. Cover the API gateway, control plane, provider routing, admin dashboard, background workers, prompt registry, evaluation system, and reference agent. Keep the gateway lightweight and move tracing, analytics, and other non-critical work to background workers. Define service responsibilities, request flow, database interactions, caching, and communication between services. Also consider provider failures, retries, timeouts, deployment, and possible bottlenecks. Review the existing repository before suggesting changes and avoid unnecessary services or infrastructure.

</details>

**Outcome:** Planned the gateway, control plane and background processing as separate responsibilities, with PostgreSQL and Redis as shared stores.

### PR-02: Database schema and vector search

**Files:** `tomato/schema.sql`, `tomato/db.py`

<details>
<summary>Prompt</summary>

Design the PostgreSQL database schema for Tomato based on the existing platform architecture. Cover teams, memberships, API keys, provider configs, routing policies, usage records, budgets, prompt versions, evaluation datasets and results, request traces, and semantic cache entries. Use pgvector for similarity search and include proper relationships, constraints, indexes, and team-level data isolation. Also consider high-volume trace storage, retry deduplication, token and cost tracking, and transaction handling for budget operations. Provide the SQL schema, indexing strategy, and migration considerations.

</details>

**Outcome:** Relational schema with constraints and indexes, and pgvector for the semantic cache.

## 2026-12-25: Add provider routing with retries, fallback and circuit breaker

### PR-03: Provider routing, reliability and fallback

**Files:** `tomato/providers.py`

<details>
<summary>Prompt</summary>

Build the provider routing system for Tomato with three policies: Cheapest, Fastest, and Best Quality. Keep routing separate from provider HTTP integrations and use a common interface for chat completions and streaming. Add configurable timeouts, retries with exponential backoff, rate-limit and 5xx handling, and circuit breakers. Support the X-Tomato-Chaos: fail-provider=<name> header for testing provider failures. Track fallback details and preserve the OpenAI API response format. Never switch providers silently after streaming has started. Include implementation and failure-handling tests.

</details>

**Outcome:** Three routing policies with retries, circuit breaker, fallback and the chaos switch. No provider switch once a stream has started.

### PR-04: Gemini compatibility

**Files:** `tomato/providers.py`

<details>
<summary>Prompt</summary>

Fix conversation-history and tool-call compatibility issues between Gemini and other LLM providers. Preserve Gemini thought signatures when replaying conversation history, but remove unsupported provider-specific metadata before sending requests to other providers. Keep standard OpenAI tool-call structures unchanged, avoid modifying the original request payload, and handle missing or malformed metadata safely. Add regression tests for multi-turn tool calls.

</details>

**Outcome:** Gemini thought signatures are kept in Gemini history and unsupported metadata is removed for other providers.

## 2026-12-25: Add per-key rate limiting and team budgets

### PR-05: Budgets and rate limits

**Files:** `tomato/limits.py`

<details>
<summary>Prompt</summary>

Implement usage limits for Tomato, including per-team token budgets, INR spending limits, and per-key requests-per-minute limits. Use atomic Redis operations to handle concurrent requests safely. Reserve estimated costs before provider execution and reconcile them with actual usage afterward. Handle failed requests, timeouts, retries, duplicate requests, and Redis unavailability. Return consistent HTTP 429 responses when limits are reached. Add unit and concurrency tests to verify that parallel requests cannot bypass limits.

</details>

**Outcome:** Per-key requests-per-minute window and per-team monthly token and INR usage in Redis.

## 2026-12-25: Add PII redaction, blocked topics and schema validation

### PR-06: Privacy, guardrails and structured output

**Files:** `tomato/guard.py`

<details>
<summary>Prompt</summary>

Add privacy and guardrail checks to Tomato's LLM gateway. Detect and redact Indian phone numbers, email addresses, Aadhaar, and PAN identifiers, including common Hindi and formatting variations. Enforce team-level blocked-topic policies and support JSON Schema validation with one controlled repair retry. Keep PII detection, topic filtering, and schema validation separate. Make sure secrets and unredacted PII are not exposed in logs or traces. Document the limitations of regex and keyword-based detection.

</details>

**Outcome:** PII redaction, blocked-topic matching and JSON-schema validation. Hindi coverage is limited to Devanagari digits.

## 2026-12-25: Add per-team semantic cache on pgvector

### PR-07: Semantic caching

**Files:** `tomato/cache.py`

<details>
<summary>Prompt</summary>

Add semantic caching to Tomato using PostgreSQL and pgvector. Support configurable similarity thresholds and TTL, with strict team-level isolation. Only reuse cached responses when the model, parameters, and context are compatible. Skip caching for tool requests, PII-redacted requests, and chaos-testing requests. Also handle expiration, invalidation, and cache hit/miss metrics. Prioritize response correctness over cache hit rate and add tests for isolation, expiration, and bypass conditions.

</details>

**Outcome:** Per-team embedding cache with exact matching on context and parameters, threshold and TTL.

## 2026-12-25: Add asynchronous trace pipeline over Redis Streams

### PR-08: Tracing and observability

**Files:** `tomato/traces.py`

<details>
<summary>Prompt</summary>

Build an asynchronous request tracing system for Tomato using Redis Streams and PostgreSQL. Capture request IDs, team and key references, provider/model details, routing policy, token usage, estimated and actual INR cost, latency, cache status, fallback details, errors, and request outcomes. Publish traces without delaying API responses. Use background workers to handle persistence, retries, duplicate events, restarts, and dead-lettering. Make sure unredacted PII is never stored and support trace lookup and aggregated usage metrics.

</details>

**Outcome:** Redis Stream for trace events with batched inserts into PostgreSQL.

## 2026-12-25: Add OpenAI-compatible chat completions gateway

### PR-09: Team authentication and API keys

**Files:** `tomato/auth.py`

<details>
<summary>Prompt</summary>

Implement team-based authentication for Tomato's OpenAI-compatible API gateway. Generate secure API keys, show them only once during creation, and store only their SHA-256 hashes. Validate incoming Bearer tokens, associate each key with its team, and support key revocation. Prevent team API keys from accessing admin endpoints. Derive team identity only from validated credentials and handle authentication errors without exposing secrets. Include authentication middleware and tests for invalid, revoked, and unauthorized keys.

</details>

**Outcome:** Hashed API keys, Bearer authentication, revocation and a separate admin token.

### PR-10: Streaming and token accounting

**Files:** `tomato/gateway.py`

<details>
<summary>Prompt</summary>

Review and improve the streaming request flow in Tomato's gateway. Check SSE formatting, OpenAI streaming compatibility, error handling, client disconnects, upstream cancellation, token usage extraction, and cost calculation. Make sure trace persistence never blocks token delivery, usage is not charged twice, and actual provider usage is recorded whenever available. Handle missing usage data and make sure background tasks are not abandoned. Add tests for normal streams, provider errors, early disconnects, and missing usage metadata.

</details>

**Outcome:** SSE relay that records usage even when the client disconnects.

## 2026-12-25: Add control plane API, prompt registry, evals and test hooks

### PR-11: Prompt registry and evaluations

**Files:** `tomato/control.py`, `tomato/evals.py`

<details>
<summary>Prompt</summary>

Build prompt version management and an evaluation system for Tomato. Support immutable numbered prompt versions, variable validation, team ownership, and explicit production promotion. Add an evaluation framework to compare different prompt versions across at least two models. Track accuracy, latency, INR cost, individual results, and aggregate reports. Run evaluations in the background and route model requests through Tomato's gateway.

</details>

**Outcome:** Numbered prompt versions with promotion, and background runs comparing versions across models.

## 2026-12-25: Add refund resolution agent running through the gateway

### PR-12: Refund agent

**Files:** `tomato/agent.py`

<details>
<summary>Prompt</summary>

Build a reference refund-resolution agent using Tomato's OpenAI-compatible gateway for all model requests. Add tools to list customer orders, retrieve order details, check refund eligibility, and initiate a mock refund. Validate tool arguments and handle missing orders, ineligible refunds, and failed tool calls. Keep business logic separate from agent orchestration and prevent duplicate refund execution. Include end-to-end tests for the complete refund flow.

</details>

**Outcome:** Tool-using agent over mock orders, calling models through the gateway.

## 2026-12-25: Add admin UI, dashboard and MCP server

### PR-13: MCP server

**Files:** `tomato/mcp.py`

<details>
<summary>Prompt</summary>

Add an MCP server to expose Tomato's operational tools.

Include three tools:

- Find the highest-spending team for a given date.
- Get aggregated platform statistics.
- Explain an individual request using its trace ID.

Use structured input schemas, validate parameters, and enforce admin authentication. Reuse existing control-plane and database services instead of duplicating logic.

Make sure API keys and PII are never exposed. Add integration tests for all three tools.

</details>

**Outcome:** `spend_by_team` and `platform_stats` tools behind the admin token.

### PR-14: Admin dashboard

**Files:** `tomato/static/index.html`

<details>
<summary>Prompt</summary>

Build an admin dashboard for Tomato using the existing control-plane APIs. Include team management, API-key creation and revocation, budget controls, provider and routing settings, prompt management, evaluation results, and request trace exploration. Add spending breakdowns and platform metrics such as p50/p95 latency, error rates, and cache hits. Keep the interface clean and easy to use, with a focus on day-to-day platform operations and maintainability.

</details>

**Outcome:** Admin page for teams, keys, prompts, evaluations, traces, statistics and the agent.

## 2026-12-25: Add worker, seed script and multi-service compose setup

### PR-15: Deployment

**Files:** `Dockerfile`, `docker-compose.yml`, `services/`

<details>
<summary>Prompt</summary>

Prepare the deployment setup for Tomato using Docker Compose and Nginx. Include the API gateway, control plane, agent, Redis, PostgreSQL with pgvector, background workers, and reverse proxy. Create the Dockerfile, Compose configuration, Nginx config, environment examples, and deployment instructions. Also review the existing Vercel configuration and explain any deployment limitations or compatibility issues.

</details>

**Outcome:** Dockerfile and Compose setup with separate gateway, control plane and worker.

## 2026-12-25: Add integration tests with mock providers

### PR-16: Test strategy and failure scenarios

**Files:** `tests/`

<details>
<summary>Prompt</summary>

Review the test coverage across Tomato's gateway, provider integrations, authentication, budgets, caching, guardrails, background workers, and refund agent. Cover normal requests, provider failures, invalid inputs, security checks, and concurrent requests. Keep unit, integration, and end-to-end tests separate. Use mock providers and predictable test data instead of real external services. Avoid flaky assertions and clearly report any important test gaps that remain.

</details>

**Outcome:** Integration tests against mock providers.

## 2026-12-25: Add load test for concurrent streams with results

### PR-17: Load testing

**Files:** `loadtest/`

<details>
<summary>Prompt</summary>

Benchmark Tomato's gateway performance separately from external LLM response times. Run 50 concurrent streaming requests using mock providers with fixed and variable latency. Measure throughput, success and failure counts, time to first token, total latency, p50/p95 latency, gateway overhead, and CPU/memory usage. Run benchmarks multiple times and provide both machine-readable results and a simple summary.

</details>

**Outcome:** Concurrent streaming load test measuring overhead apart from provider latency. The first results were above the target.

## 2026-12-25: Admit requests atomically, trace every outcome and add half-open breaker probes

**PR-05 (continued):** Admission moved to one atomic Redis script with cost reservation.

**PR-03 (continued):** The circuit breaker gained a single half-open probe.

## 2026-12-25: Redact spoken phone numbers and add eval match modes

**PR-06 (continued):** Added redaction of spelled-out phone numbers.

## 2026-12-26: Add outage drill, spend forecast, trace explain tool and capped test teams

**PR-13 (continued):** Added the `explain_request` tool.

## 2026-12-26: Fix Gemini fallback mid tool loop, redact every outbound field and fail over before the first token

**PR-04 (continued):** Tool history from other providers is signed before it is sent to Gemini.

## 2026-12-26: Run evals through the gateway and keep trace enqueue off the request path

**PR-11 (continued):** Evaluation requests now go through the gateway.

## 2026-12-26: Split agent, trace writer and eval runner into their own services

**PR-15 (continued):** Added Nginx routing, the agent service and the Vercel configuration.

## 2026-12-26: Warm up the load test, vary mock latency and record results

**PR-17 (continued):** Added warm-up and variable mock latency, and recorded repeated runs.

## 2026-12-26: Update Documentation

### PR-18: Documentation and repository review

**Files:** `README.md`, `ARCHITECTURE.md`, `docs/`

<details>
<summary>Prompt</summary>

Review the Tomato repository and update the developer documentation to match the actual implementation. Cover architecture, local setup, environment variables, providers, API usage, authentication, routing, budgets, rate limits, caching, guardrails, tracing, prompt management, evaluations, agent, MCP, and admin dashboard. Also document Docker and Vercel deployment, testing, and load testing. Check the existing code against the documentation and point out anything missing, outdated, or incorrectly documented.

</details>

**Outcome:** README setup, configuration and API reference, and architecture notes matched to the code.
