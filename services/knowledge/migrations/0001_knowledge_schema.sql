-- 0001 Knowledge schema bootstrap (M4). Target: PostgreSQL 16 + pgvector >= 0.7.
-- Applied in filename order by pingala_knowledge.migrate; each file runs in one transaction.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS knowledge;

CREATE TABLE IF NOT EXISTS knowledge.schema_migrations (
    version     text PRIMARY KEY,
    applied_at  timestamptz NOT NULL DEFAULT now()
);
