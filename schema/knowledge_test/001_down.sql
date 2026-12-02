\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF current_database() <> 'yhct_db' THEN
        RAISE EXCEPTION 'Expected yhct_db';
    END IF;
    IF EXISTS (SELECT 1 FROM yhct_knowledge_test.entity)
       OR EXISTS (SELECT 1 FROM yhct_knowledge_test.source_passage) THEN
        RAISE EXCEPTION 'Pilot contains data. Stop and plan an explicit, backed-up removal.';
    END IF;
END $$;

DROP VIEW yhct_knowledge_test.current_verified_evidence;
DROP VIEW yhct_knowledge_test.verified_evidence;
DROP TABLE yhct_knowledge_test.extraction_checkpoint;
DROP TABLE yhct_knowledge_test.review_event;
DROP TABLE yhct_knowledge_test.entity_alias;
DROP TABLE yhct_knowledge_test.relation_evidence;
DROP TABLE yhct_knowledge_test.relation;
DROP TABLE yhct_knowledge_test.source_passage;
DROP TABLE yhct_knowledge_test.entity;
DROP SCHEMA yhct_knowledge_test RESTRICT;
COMMIT;
