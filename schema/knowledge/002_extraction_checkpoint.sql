BEGIN;

CREATE TABLE yhct_knowledge.extraction_checkpoint (
    silver_version bigint NOT NULL CHECK (silver_version >= 0),
    input_sha256 text NOT NULL CHECK (input_sha256 ~ '^[a-f0-9]{64}$'),
    extractor_revision text NOT NULL CHECK (extractor_revision <> ''),
    candidate_count integer NOT NULL CHECK (candidate_count >= 0),
    completed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (silver_version, input_sha256, extractor_revision)
);

REVOKE ALL ON yhct_knowledge.extraction_checkpoint FROM PUBLIC;

COMMIT;
