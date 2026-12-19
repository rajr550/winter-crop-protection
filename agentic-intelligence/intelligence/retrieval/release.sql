-- Install in a new, disposable database only. No shared operational index.
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
CREATE SCHEMA rag_eval;
REVOKE ALL ON SCHEMA rag_eval FROM PUBLIC;
CREATE TABLE rag_eval.releases (
 id text PRIMARY KEY, manifest jsonb NOT NULL, created timestamptz DEFAULT now()
);
CREATE TABLE rag_eval.passages (
 release text REFERENCES rag_eval.releases, hash text, version text NOT NULL,
 model text NOT NULL, passage text NOT NULL CHECK (length(passage) BETWEEN 1 AND 2400),
 embedding public.vector NOT NULL, PRIMARY KEY (release,hash)
);
CREATE TABLE rag_eval.active (
 singleton boolean PRIMARY KEY CHECK (singleton), release text REFERENCES rag_eval.releases
);
CREATE TABLE rag_eval.revocations (
 hash text PRIMARY KEY, revoked_at timestamptz DEFAULT now()
);
CREATE TABLE rag_eval.decisions (
 id uuid PRIMARY KEY, release text REFERENCES rag_eval.releases, record jsonb NOT NULL,
 created timestamptz DEFAULT now()
);
-- Runtime can only read evidence. A separate append-only audit grant stores decisions.
GRANT USAGE ON SCHEMA rag_eval TO rag_index,rag_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA rag_eval TO rag_reader,rag_index;
GRANT INSERT ON rag_eval.decisions TO rag_reader;
GRANT INSERT ON rag_eval.releases,rag_eval.passages,rag_eval.revocations TO rag_index;
GRANT INSERT,UPDATE ON rag_eval.active TO rag_index;
