BEGIN;

CREATE SCHEMA yhct_knowledge;
REVOKE ALL ON SCHEMA yhct_knowledge FROM PUBLIC;

CREATE TABLE yhct_knowledge.source_passage (
    source_passage_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id varchar(20) NOT NULL,
    version varchar(20) NOT NULL,
    manifest_id text NOT NULL,
    passage_id text NOT NULL CHECK (passage_id ~ '^PSG-[a-f0-9]+$'),
    page_or_section text NOT NULL,
    file_sha256 text NOT NULL CHECK (file_sha256 ~ '^[a-f0-9]{64}$'),
    silver_sha256 text NOT NULL CHECK (silver_sha256 ~ '^[a-f0-9]{64}$'),
    FOREIGN KEY (document_id, version)
        REFERENCES yhct_ops.document_version_history (document_id, version),
    UNIQUE (document_id, version, manifest_id, passage_id)
);

CREATE TABLE yhct_knowledge.relation_evidence (
    relation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    relation_key text NOT NULL UNIQUE CHECK (relation_key ~ '^[a-f0-9]{64}$'),
    source_passage_id bigint NOT NULL REFERENCES yhct_knowledge.source_passage,
    kind text NOT NULL CHECK (kind IN ('symptom', 'herb')),
    term_key text NOT NULL CHECK (term_key <> ''),
    term text NOT NULL CHECK (term <> ''),
    disease text NOT NULL CHECK (disease <> ''),
    pattern text NOT NULL DEFAULT '',
    formula text NOT NULL DEFAULT '',
    heading_page integer,
    excerpt text NOT NULL CHECK (excerpt <> ''),
    start_offset integer NOT NULL CHECK (start_offset >= 0),
    end_offset integer NOT NULL,
    CHECK (end_offset = start_offset + char_length(excerpt))
);

CREATE INDEX relation_lookup ON yhct_knowledge.relation_evidence (kind, term_key);

CREATE TABLE yhct_knowledge.review_event (
    review_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    relation_id bigint NOT NULL REFERENCES yhct_knowledge.relation_evidence,
    reviewer text NOT NULL CHECK (btrim(reviewer) <> ''),
    note text NOT NULL CHECK (btrim(note) <> ''),
    decision text NOT NULL CHECK (decision IN ('approve', 'reject')),
    reviewed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX latest_knowledge_review ON yhct_knowledge.review_event (relation_id, review_id DESC);

CREATE VIEW yhct_knowledge.verified_relations AS
SELECT r.relation_id, r.kind, r.term_key, r.term, r.disease, r.pattern, r.formula,
       p.document_id, p.version, p.manifest_id, p.passage_id, p.page_or_section,
       r.excerpt, p.silver_sha256
FROM yhct_knowledge.relation_evidence AS r
JOIN yhct_knowledge.source_passage AS p USING (source_passage_id)
JOIN yhct_ops.document_version_history AS v
    ON v.document_id = p.document_id AND v.version = p.version
    AND lower(v.file_hash_sha256) = p.file_sha256
JOIN LATERAL (
    SELECT decision FROM yhct_knowledge.review_event
    WHERE relation_id = r.relation_id ORDER BY review_id DESC LIMIT 1
) AS latest ON latest.decision = 'approve'
WHERE EXISTS (
    SELECT 1 FROM yhct_ops.document_processing_log AS log
    WHERE log.document_id = p.document_id AND log.version = p.version
      AND log.stage = 'rag_ready'
);

REVOKE ALL ON ALL TABLES IN SCHEMA yhct_knowledge FROM PUBLIC;
COMMIT;
