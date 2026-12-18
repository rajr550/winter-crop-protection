-- Apply as the database owner, separately from API and indexer startup.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS public.m3_excerpts (
    sha256 text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    passage text NOT NULL CHECK (length(passage) BETWEEN 1 AND 2400),
    object_version text NOT NULL,
    model text NOT NULL,
    embedding vector(1024) NOT NULL,
    indexed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
REVOKE ALL ON public.m3_excerpts FROM PUBLIC;
