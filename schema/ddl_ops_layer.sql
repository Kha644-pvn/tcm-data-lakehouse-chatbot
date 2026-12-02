CREATE SCHEMA IF NOT EXISTS yhct_ops;

CREATE TABLE IF NOT EXISTS yhct_ops.document_processing_log (
    log_id          BIGSERIAL PRIMARY KEY,

    document_id     VARCHAR(20) NOT NULL,

    run_id          VARCHAR(36) NOT NULL,

    version         VARCHAR(20) NOT NULL,

    stage           VARCHAR(40) NOT NULL
        CHECK (
            stage IN (
                'uploaded',
                'bronze_ingested',
                'silver_cleaned',
                'silver_qa_passed',
                'rag_ready',
                'gold_review_pending',
                'gold_loaded',
                'failed'
            )
        ),

    status_detail   TEXT,

    processed_by    VARCHAR(50) NOT NULL DEFAULT 'api',

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_ops_log_document
        FOREIGN KEY (document_id)
        REFERENCES yhct_gold.document(document_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_ops_log_document_time
ON yhct_ops.document_processing_log (
    document_id,
    created_at DESC
);


CREATE TABLE IF NOT EXISTS yhct_ops.document_version_history (
    version_id          BIGSERIAL PRIMARY KEY,

    document_id         VARCHAR(20) NOT NULL,

    version             VARCHAR(20) NOT NULL,

    file_name           TEXT NOT NULL,

    file_hash_sha256    VARCHAR(64) NOT NULL,

    file_size_bytes     BIGINT NOT NULL,

    storage_path        TEXT NOT NULL,

    changed_note        TEXT,

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_ops_version_document
        FOREIGN KEY (document_id)
        REFERENCES yhct_gold.document(document_id)
        ON DELETE CASCADE,

    CONSTRAINT uq_ops_document_version
        UNIQUE (document_id, version),

    CONSTRAINT uq_ops_document_hash
        UNIQUE (document_id, file_hash_sha256)
);

CREATE INDEX IF NOT EXISTS idx_ops_version_hash
ON yhct_ops.document_version_history(file_hash_sha256);