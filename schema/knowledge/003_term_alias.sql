BEGIN;

CREATE TABLE IF NOT EXISTS yhct_knowledge.term_alias (
    kind text NOT NULL CHECK (kind IN ('symptom', 'herb')),
    alias_key text NOT NULL CHECK (btrim(alias_key) <> '' AND alias_key = lower(btrim(alias_key))),
    canonical_term_key text NOT NULL CHECK (
        btrim(canonical_term_key) <> '' AND canonical_term_key = lower(btrim(canonical_term_key))
    ),
    status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'verified', 'rejected')),
    reviewer text,
    review_note text,
    reviewed_at timestamptz,
    PRIMARY KEY (kind, alias_key, canonical_term_key),
    CHECK (alias_key <> canonical_term_key),
    CHECK (
        status <> 'verified' OR (
            reviewer IS NOT NULL AND btrim(reviewer) <> ''
            AND review_note IS NOT NULL AND btrim(review_note) <> ''
            AND reviewed_at IS NOT NULL
        )
    )
);

COMMENT ON TABLE yhct_knowledge.term_alias IS
    'Lookup aliases normalized using rag.treatment_lookup.identity. Only reviewed mappings to a term with verified evidence can affect answers.';
REVOKE ALL ON yhct_knowledge.term_alias FROM PUBLIC;

COMMIT;
