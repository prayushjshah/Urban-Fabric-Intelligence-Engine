-- 0003 Vector tables with HNSW cosine indexes.
--
-- Dimensions are fixed per column (pgvector requirement) and mirrored in
-- pingala_knowledge.store (FORM_DIM, FEEL_DIM, TEXT_DIM); a unit test keeps them in sync.
--   form: features ordered by feature_index_version, zero-padded to 256 (room for ~150 base
--         features plus growth; exceeding 256 needs a new migration).
--   feel: the 8 FeelVector scores.
--   text: deterministic hashed text/tag embedding (placeholder until a learned encoder lands).
-- form and feel embeddings are stored CENTRED (value - 0.5) so cosine similarity discriminates
-- between all-positive 0..1 score vectors; padding and missing dimensions are 0 (neutral).

CREATE TABLE IF NOT EXISTS knowledge.form_vectors (
    sample_id              char(26) PRIMARY KEY REFERENCES knowledge.samples (id) ON DELETE CASCADE,
    feature_index_version  text NOT NULL CHECK (feature_index_version ~ '^\d+\.\d+\.\d+$'),
    dims                   smallint NOT NULL CHECK (dims > 0 AND dims <= 256),
    features               real[] NOT NULL,
    estimated_mask         boolean[],
    embedding              vector(256) NOT NULL,
    version_stamp          jsonb NOT NULL,
    created_at             timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS knowledge.feel_vectors (
    sample_id      char(26) PRIMARY KEY REFERENCES knowledge.samples (id) ON DELETE CASCADE,
    scores         jsonb NOT NULL,
    description    text NOT NULL,
    confidence     real NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    embedding      vector(8) NOT NULL,
    version_stamp  jsonb NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS knowledge.text_embeddings (
    sample_id   char(26) PRIMARY KEY REFERENCES knowledge.samples (id) ON DELETE CASCADE,
    model       text NOT NULL,
    source_text text NOT NULL,
    embedding   vector(384) NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS form_vectors_embedding_hnsw
    ON knowledge.form_vectors USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS feel_vectors_embedding_hnsw
    ON knowledge.feel_vectors USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS text_embeddings_embedding_hnsw
    ON knowledge.text_embeddings USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
