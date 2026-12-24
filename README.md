# Tomato AI Platform
An OpenAI-compatible LLM gateway with routing, guardrails, budgets, prompt registry, evals and tracing, plus a refund-resolution agent built on it.

## Setup

Requires Python 3.13, PostgreSQL with pgvector, Redis and at least one provider API key.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```
