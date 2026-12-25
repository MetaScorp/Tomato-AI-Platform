CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS teams (
    id serial PRIMARY KEY,
    name text UNIQUE NOT NULL,
    policy text NOT NULL DEFAULT 'cheapest',
    routes jsonb NOT NULL DEFAULT '{}',
    rpm int NOT NULL DEFAULT 60,
    token_budget bigint,
    budget_inr double precision,
    blocked_topics jsonb NOT NULL DEFAULT '[]',
    cache_threshold double precision NOT NULL DEFAULT 0.95,
    cache_ttl int NOT NULL DEFAULT 3600,
    ab jsonb,
    shadow jsonb
);

CREATE TABLE IF NOT EXISTS keys (
    id serial PRIMARY KEY,
    team_id int NOT NULL REFERENCES teams ON DELETE CASCADE,
    hash text UNIQUE NOT NULL,
    prefix text NOT NULL,
    revoked boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS prompts (
    name text,
    version int,
    template text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (name, version)
);

CREATE TABLE IF NOT EXISTS live_prompts (name text PRIMARY KEY, version int NOT NULL);

CREATE TABLE IF NOT EXISTS datasets (name text PRIMARY KEY, cases jsonb NOT NULL);

CREATE TABLE IF NOT EXISTS runs (
    id text PRIMARY KEY,
    config jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued',
    results jsonb NOT NULL DEFAULT '[]',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS cache (
    id bigserial PRIMARY KEY,
    team_id int NOT NULL,
    context text NOT NULL,
    embedding vector(768) NOT NULL,
    response jsonb NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS cache_lookup ON cache (team_id, context);

CREATE TABLE IF NOT EXISTS traces (
    id text PRIMARY KEY,
    ts timestamptz NOT NULL,
    team_id int,
    route text,
    provider text,
    model text,
    variant text,
    status int,
    prompt_tokens int,
    completion_tokens int,
    cost_inr double precision,
    latency_ms double precision,
    overhead_ms double precision,
    cache_hit boolean,
    fallback boolean,
    attempts jsonb,
    shadow_of text,
    request text,
    response text
);
ALTER TABLE traces ADD COLUMN IF NOT EXISTS session text;
ALTER TABLE traces ADD COLUMN IF NOT EXISTS decision jsonb;
CREATE INDEX IF NOT EXISTS traces_ts ON traces (ts);

CREATE TABLE IF NOT EXISTS orders (
    id text PRIMARY KEY,
    customer_id text NOT NULL,
    item text NOT NULL,
    amount int NOT NULL,
    status text NOT NULL,
    delivered_at timestamptz,
    refunded boolean NOT NULL DEFAULT false
);
INSERT INTO orders (id, customer_id, item, amount, status, delivered_at) VALUES
    ('TOM-1001', 'cust-1', 'Paneer Biryani', 349, 'delivered', now() - interval '1 day'),
    ('TOM-1002', 'cust-1', 'Family Feast', 2899, 'delivered', now() - interval '2 days'),
    ('TOM-1003', 'cust-1', 'Masala Dosa', 149, 'out_for_delivery', NULL),
    ('TOM-2001', 'cust-2', 'Margherita Pizza', 399, 'delivered', now() - interval '30 days')
ON CONFLICT DO NOTHING;
