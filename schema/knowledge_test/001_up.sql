\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '40s';

DO $$
BEGIN
    IF current_database() <> 'yhct_db' THEN
        RAISE EXCEPTION 'Expected yhct_db';
    END IF;
END $$;

CREATE SCHEMA yhct_knowledge_test;
REVOKE ALL ON SCHEMA yhct_knowledge_test FROM PUBLIC;
SET LOCAL search_path TO yhct_knowledge_test, pg_catalog;

CREATE TABLE entity (
    entity_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_key text NOT NULL UNIQUE CHECK (btrim(entity_key) <> ''),
    kind text NOT NULL CHECK (kind IN ('disease', 'pattern', 'principle', 'formula', 'medication_block', 'herb')),
    display_name text NOT NULL CHECK (btrim(display_name) <> ''),
    gold_disease_id varchar(20) REFERENCES yhct_gold.disease_syndrome ON DELETE RESTRICT,
    gold_formula_id varchar(20) REFERENCES yhct_gold.herbal_formula ON DELETE RESTRICT,
    gold_herb_id varchar(20) REFERENCES yhct_gold.herb ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (entity_id, kind),
    CHECK (
        (gold_disease_id IS NULL OR kind IN ('disease', 'pattern'))
        AND (gold_formula_id IS NULL OR kind = 'formula')
        AND (gold_herb_id IS NULL OR kind = 'herb')
    )
);

CREATE TABLE source_passage (
    source_passage_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id varchar(20) NOT NULL,
    version varchar(20) NOT NULL,
    manifest_id text NOT NULL CHECK (btrim(manifest_id) <> ''),
    passage_id text NOT NULL CHECK (passage_id ~ '^PSG-[a-f0-9]+$'),
    page_label text NOT NULL CHECK (btrim(page_label) <> ''),
    pdf_page integer NOT NULL CHECK (pdf_page > 0),
    file_sha256 text NOT NULL CHECK (file_sha256 ~ '^[a-f0-9]{64}$'),
    silver_sha256 text NOT NULL CHECK (silver_sha256 ~ '^[a-f0-9]{64}$'),
    silver_length integer NOT NULL CHECK (silver_length > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (document_id, version)
        REFERENCES yhct_ops.document_version_history (document_id, version) ON DELETE RESTRICT,
    UNIQUE (document_id, version, manifest_id, passage_id),
    UNIQUE (source_passage_id, silver_length)
);

CREATE TABLE relation (
    relation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subject_id bigint NOT NULL,
    subject_kind text NOT NULL,
    predicate text NOT NULL,
    object_id bigint NOT NULL,
    object_kind text NOT NULL,
    scope_key text NOT NULL CHECK (btrim(scope_key) <> ''),
    status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'verified', 'rejected', 'superseded')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (subject_id, subject_kind) REFERENCES entity (entity_id, kind) ON DELETE RESTRICT,
    FOREIGN KEY (object_id, object_kind) REFERENCES entity (entity_id, kind) ON DELETE RESTRICT,
    UNIQUE (subject_id, predicate, object_id, scope_key),
    CHECK (
        subject_id <> object_id AND (
            (predicate = 'has_pattern' AND subject_kind = 'disease' AND object_kind = 'pattern')
            OR (predicate = 'has_subpattern' AND subject_kind = 'pattern' AND object_kind = 'pattern')
            OR (predicate = 'has_principle' AND subject_kind = 'pattern' AND object_kind = 'principle')
            OR (predicate = 'has_formula' AND subject_kind IN ('pattern', 'principle') AND object_kind = 'formula')
            OR (predicate = 'has_medication_block' AND subject_kind = 'pattern' AND object_kind = 'medication_block')
            OR (predicate = 'has_ingredient' AND subject_kind IN ('formula', 'medication_block') AND object_kind = 'herb')
        )
    )
);

CREATE TABLE relation_evidence (
    evidence_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    relation_id bigint NOT NULL REFERENCES relation ON DELETE RESTRICT,
    source_passage_id bigint NOT NULL,
    silver_length integer NOT NULL,
    offset_start integer NOT NULL CHECK (offset_start >= 0),
    offset_end integer NOT NULL,
    raw_excerpt text NOT NULL,
    pdf_transcription text,
    section_path text NOT NULL CHECK (btrim(section_path) <> ''),
    extraction_method text NOT NULL CHECK (btrim(extraction_method) <> ''),
    extractor_version text NOT NULL CHECK (btrim(extractor_version) <> ''),
    status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'verified', 'rejected', 'superseded')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (source_passage_id, silver_length)
        REFERENCES source_passage (source_passage_id, silver_length) ON DELETE RESTRICT,
    CHECK (offset_end > offset_start AND offset_end <= silver_length
           AND char_length(raw_excerpt) = offset_end - offset_start),
    UNIQUE (relation_id, source_passage_id, offset_start, offset_end)
);

CREATE TABLE entity_alias (
    alias_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_id bigint NOT NULL REFERENCES entity ON DELETE RESTRICT,
    source_passage_id bigint NOT NULL REFERENCES source_passage ON DELETE RESTRICT,
    alias_text text NOT NULL CHECK (btrim(alias_text) <> ''),
    normalized_key text NOT NULL CHECK (btrim(normalized_key) <> ''),
    alias_type text NOT NULL CHECK (alias_type IN ('synonym', 'ocr_variant')),
    status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'verified', 'rejected', 'superseded')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (entity_id, source_passage_id, alias_type, alias_text)
);

CREATE TABLE review_event (
    review_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    evidence_id bigint NOT NULL REFERENCES relation_evidence ON DELETE RESTRICT,
    decision text NOT NULL CHECK (decision IN ('approve', 'reject')),
    reviewer text NOT NULL CHECK (btrim(reviewer) <> ''),
    note text NOT NULL CHECK (btrim(note) <> ''),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE extraction_checkpoint (
    source_passage_id bigint NOT NULL REFERENCES source_passage ON DELETE RESTRICT,
    silver_sha256 text NOT NULL CHECK (silver_sha256 ~ '^[a-f0-9]{64}$'),
    extractor_version text NOT NULL CHECK (btrim(extractor_version) <> ''),
    candidate_count integer NOT NULL CHECK (candidate_count >= 0),
    completed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source_passage_id, silver_sha256, extractor_version)
);

CREATE INDEX relation_object_idx ON relation (object_id, predicate);
CREATE INDEX evidence_source_idx ON relation_evidence (source_passage_id);
CREATE INDEX alias_lookup_idx ON entity_alias (normalized_key) WHERE status = 'verified';
CREATE INDEX review_latest_idx ON review_event (evidence_id, review_id DESC);

-- Explicit-version view. The caller must constrain the document/version it is asking about.
CREATE VIEW verified_evidence AS
SELECT r.relation_id, r.predicate, r.scope_key,
       subject.entity_key AS subject_key, subject.display_name AS subject_name,
       target.entity_key AS object_key, target.display_name AS object_name,
       p.document_id, p.version, p.manifest_id, p.passage_id, p.page_label, p.pdf_page,
       e.evidence_id, e.section_path, e.offset_start, e.offset_end, e.raw_excerpt, e.pdf_transcription
FROM relation r
JOIN entity subject ON subject.entity_id = r.subject_id
JOIN entity target ON target.entity_id = r.object_id
JOIN relation_evidence e ON e.relation_id = r.relation_id AND e.status = 'verified'
JOIN source_passage p ON p.source_passage_id = e.source_passage_id
JOIN yhct_ops.document_version_history v
    ON v.document_id = p.document_id AND v.version = p.version AND v.file_hash_sha256 = p.file_sha256
JOIN LATERAL (
    SELECT decision FROM review_event WHERE evidence_id = e.evidence_id ORDER BY review_id DESC LIMIT 1
) review ON review.decision = 'approve'
WHERE r.status = 'verified';

CREATE VIEW current_verified_evidence AS
SELECT evidence.*
FROM verified_evidence evidence
JOIN yhct_gold.document d ON d.document_id = evidence.document_id AND d.version = evidence.version;

REVOKE ALL ON ALL TABLES IN SCHEMA yhct_knowledge_test FROM PUBLIC;
COMMIT;
