\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path TO yhct_knowledge_test, pg_catalog;

DO $$
DECLARE
    sample bigint;
BEGIN
    IF (SELECT count(*) FROM source_passage WHERE document_id='SRC-05' AND version='v1.0'
        AND manifest_id='MF-0006' AND passage_id='PSG-a9bc906e061a56304dbda777' AND pdf_page=443) <> 1
        OR (SELECT count(*) FROM source_passage) <> 1
        OR (SELECT count(*) FROM entity) <> 10
        OR (SELECT count(*) FROM relation WHERE status='candidate') <> 9
        OR (SELECT count(*) FROM relation_evidence WHERE status='candidate') <> 9
        OR (SELECT count(*) FROM entity_alias WHERE status='candidate' AND alias_type='ocr_variant') <> 3
        OR (SELECT count(*) FROM relation WHERE predicate='has_ingredient') <> 6
        OR (SELECT count(*) FROM extraction_checkpoint WHERE candidate_count=9) <> 1
        OR EXISTS (SELECT 1 FROM review_event)
        OR EXISTS (SELECT 1 FROM current_verified_evidence) THEN
        RAISE EXCEPTION 'Unexpected pilot counts, source, or visibility';
    END IF;

    SELECT min(evidence_id) INTO sample FROM relation_evidence;
    BEGIN
        UPDATE relation_evidence SET offset_end = silver_length + 1 WHERE evidence_id = sample;
        RAISE EXCEPTION 'Out-of-range evidence span accepted';
    EXCEPTION WHEN check_violation THEN
        NULL;
    END;
    BEGIN
        UPDATE relation SET object_kind = 'formula' WHERE predicate = 'has_ingredient';
        RAISE EXCEPTION 'Invalid relation type accepted';
    EXCEPTION WHEN check_violation OR foreign_key_violation THEN
        NULL;
    END;

    UPDATE relation SET status='verified';
    IF EXISTS (SELECT 1 FROM verified_evidence) THEN
        RAISE EXCEPTION 'Approved relation exposed unverified evidence';
    END IF;

    UPDATE relation_evidence SET status='verified';
    IF EXISTS (SELECT 1 FROM verified_evidence) THEN
        RAISE EXCEPTION 'Verified status exposed evidence without review event';
    END IF;

    -- Explicit test IDs prevent a rolled-back rehearsal from advancing the sequence.
    INSERT INTO review_event (review_id, evidence_id, decision, reviewer, note)
        OVERRIDING SYSTEM VALUE
    SELECT evidence_id, evidence_id, 'approve', 'rollback_test', 'Publication gate rehearsal'
    FROM relation_evidence;
    IF (SELECT count(*) FROM verified_evidence WHERE document_id='SRC-05' AND version='v1.0') <> 9
       OR (SELECT count(*) FROM current_verified_evidence) <> 9 THEN
        RAISE EXCEPTION 'Reviewed evidence did not become visible';
    END IF;

    INSERT INTO review_event (review_id, evidence_id, decision, reviewer, note)
        OVERRIDING SYSTEM VALUE
    VALUES (1000000, sample, 'reject', 'rollback_test', 'Revocation rehearsal');
    IF (SELECT count(*) FROM current_verified_evidence) <> 8 THEN
        RAISE EXCEPTION 'Revoked evidence remained visible';
    END IF;

    UPDATE source_passage SET file_sha256 = repeat('0', 64);
    IF EXISTS (SELECT 1 FROM current_verified_evidence) THEN
        RAISE EXCEPTION 'Evidence with mismatched source file hash remained visible';
    END IF;
END $$;

ROLLBACK;

SELECT (SELECT count(*) FROM yhct_knowledge_test.relation WHERE status='candidate') AS candidate_relations,
       (SELECT count(*) FROM yhct_knowledge_test.relation_evidence WHERE status='candidate') AS candidate_evidence,
       (SELECT count(*) FROM yhct_knowledge_test.review_event) AS persisted_review_events,
       (SELECT count(*) FROM yhct_knowledge_test.current_verified_evidence) AS published;
