DO $$
DECLARE
    target_schema TEXT;
BEGIN

    -- Tự xác định bảng hiện nằm ở schema nào
    IF to_regclass(
        'yhct_ops.document_processing_log'
    ) IS NOT NULL THEN

        target_schema := 'yhct_ops';

    ELSIF to_regclass(
        'yhct_gold.document_processing_log'
    ) IS NOT NULL THEN

        target_schema := 'yhct_gold';

    ELSE
        RAISE EXCEPTION
            'Không tìm thấy document_processing_log';
    END IF;


    -- Xóa constraint cũ
    EXECUTE format(
        'ALTER TABLE %I.document_processing_log
         DROP CONSTRAINT IF EXISTS
         document_processing_log_stage_check',
        target_schema
    );


    -- Tạo lại constraint mới
    EXECUTE format(
        $sql$
        ALTER TABLE %I.document_processing_log
        ADD CONSTRAINT document_processing_log_stage_check
        CHECK (
            stage IN (
                'uploaded',
                'bronze_ingested',
                'silver_cleaned',
                'quality_checked',
                'silver_qa_passed',
                'gold_loaded',
                'rag_ready',
                'rag_indexed',
                'failed'
            )
        )
        $sql$,
        target_schema
    );

    RAISE NOTICE
        'Updated constraint on %.document_processing_log',
        target_schema;

END $$;