# Engineering Log

Decisions and technical changes, in commit order.

## 2026-12-25: Add configuration, database layer and schema

### ADR-0001: PostgreSQL with pgvector as the only database

**Context.** The platform needs relational data (teams, keys, prompts, evaluations, traces) and vector search for the semantic cache.

**Options considered.** PostgreSQL alone; separate relational and vector databases; PostgreSQL with pgvector.

**Decision.** PostgreSQL with the pgvector extension, with the schema applied on first connection under an advisory lock.

**Consequences.** One datastore to run and back up. A large trace table may later need partitioning.

Configuration is read from environment variables, with a default model catalog that can be replaced through `PROVIDERS` and `MODELS`.
