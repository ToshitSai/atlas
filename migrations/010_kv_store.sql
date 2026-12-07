-- 010_kv_store.sql
-- Ensure the durable key-value store exists for auth accounts, email index, and runtime state.

CREATE TABLE IF NOT EXISTS kv_store (
    namespace   TEXT        NOT NULL,
    key         TEXT        NOT NULL,
    value       JSONB       NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (namespace, key)
);
