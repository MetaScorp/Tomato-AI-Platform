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
