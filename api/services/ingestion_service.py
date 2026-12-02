import uuid
from api.database import open_connection

from api.services.manifest_service import (
    find_by_source_id,
)

from api.services.minio_service import (
    download_to_temp,
    cleanup_temp_file,
)

from api.services.processing_log_service import (
    append_processing_log,
    get_processing_history,
)

from pipeline.bronze.ingest_bronze import (
    ingest_single_document,
    manifest_already_ingested,
)

from pipeline.silver.transform_silver import (
    transform_single_document,
)

from pipeline.silver.check_silver_quality import (
    check_single_document_quality,
)


# ============================================================
# INTERNAL HELPERS
# ============================================================

def _get_current_version(
    document_id: str,
) -> str:
    """
    Lấy version hiện tại của document
    từ yhct_gold.document.
    """

    with open_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT version
                FROM yhct_gold.document
                WHERE document_id = %s
                """,
                (
                    document_id,
                ),
            )

            row = cur.fetchone()

    if row is None:

        raise RuntimeError(
            f"Không tìm thấy document "
            f"{document_id}."
        )

    return row[0]


def _get_latest_uploaded_run_id(
    document_id: str,
    version: str,
) -> str:
    """
    Lấy run_id của lần upload gốc.
    Dùng làm run đầu tiên nếu chưa có retry.
    """

    history = get_processing_history(
        document_id
    )

    matches = [
        row
        for row in history
        if (
            row["version"] == version
            and row["stage"] == "uploaded"
        )
    ]

    if not matches:

        raise RuntimeError(
            f"Không tìm thấy stage uploaded "
            f"cho {document_id} {version}."
        )

    return matches[-1]["run_id"]

def _resolve_pipeline_run_id(
    document_id: str,
    version: str,
) -> str:
    """
    Quy tắc:

    - Nếu version chưa từng failed:
      dùng run_id của uploaded.

    - Nếu version đã failed nhưng chưa rag_ready:
      tạo run_id mới cho retry.

    - Nếu đã rag_ready:
      caller sẽ return sớm.
    """

    history = get_processing_history(
        document_id
    )

    version_history = [
        row
        for row in history
        if row["version"] == version
    ]

    has_failed = any(
        row["stage"] == "failed"
        for row in version_history
    )

    has_rag_ready = any(
        row["stage"] == "rag_ready"
        for row in version_history
    )

    if has_rag_ready:
        # Giá trị này thực tế sẽ không được
        # dùng vì pipeline return sớm.
        ready_rows = [
            row
            for row in version_history
            if row["stage"] == "rag_ready"
        ]

        return ready_rows[-1]["run_id"]

    if has_failed:
        return str(
            uuid.uuid4()
        )

    return _get_latest_uploaded_run_id(
        document_id,
        version,
    )

def _stage_exists(
    *,
    document_id: str,
    version: str,
    run_id: str,
    stage: str,
) -> bool:
    """
    Kiểm tra stage đã được ghi cho
    đúng run hay chưa.
    """

    history = get_processing_history(
        document_id
    )

    return any(
        (
            row["version"] == version
            and row["run_id"] == run_id
            and row["stage"] == stage
        )
        for row in history
    )


def _log_stage_once(
    *,
    document_id: str,
    version: str,
    run_id: str,
    stage: str,
    status_detail: str,
    processed_by: str = "pipeline",
) -> bool:
    """
    Chỉ ghi stage nếu stage đó chưa tồn tại
    trong cùng document/version/run_id.

    Return:
        True  -> vừa ghi mới
        False -> đã tồn tại
    """

    if _stage_exists(
        document_id=document_id,
        version=version,
        run_id=run_id,
        stage=stage,
    ):
        return False

    append_processing_log(
        document_id=document_id,
        run_id=run_id,
        version=version,
        stage=stage,
        status_detail=status_detail,
        processed_by=processed_by,
    )

    return True


# ============================================================
# MAIN PIPELINE
# ============================================================

def run_document_pipeline(
    document_id: str,
):
    """
    Chạy pipeline incremental cho
    version hiện tại của một document.

    Flow:

        uploaded
            ↓
        bronze_ingested
            ↓
        silver_cleaned
            ↓
        silver_qa_passed
            ↓
        rag_ready

    Hàm được thiết kế idempotent:
    các layer/stage đã hoàn thành
    sẽ không bị ghi lặp.
    """

    document_id = (
        document_id
        .strip()
        .upper()
    )

    version = None
    run_id = None
    manifest_id = None

    result = {
        "document_id":
            document_id,

        "version":
            None,

        "manifest_id":
            None,

        "run_id":
            None,

        "status":
            "started",

        "bronze":
            None,

        "silver":
            None,

        "qa":
            None,
    }

    try:

        # ====================================================
        # 1. CURRENT VERSION
        # ====================================================

        version = _get_current_version(
            document_id
        )

        result["version"] = (
            version
        )

        # ====================================================
        # 2. FIND MANIFEST
        # ====================================================

        manifest_rows = (
            find_by_source_id(
                document_id
            )
        )

        matches = [
            row
            for row in manifest_rows
            if row["version"] == version
        ]

        if len(matches) != 1:

            raise RuntimeError(
                "Cần đúng 1 manifest cho "
                f"{document_id} {version}; "
                f"tìm thấy {len(matches)}."
            )

        manifest = matches[0]

        manifest_id = (
            manifest["manifest_id"]
        )

        file_name = (
            manifest["file_name"]
        )

        storage_path = (
            manifest["storage_path"]
        )

        result["manifest_id"] = (
            manifest_id
        )

        # ====================================================
        # 3. RESOLVE RUN_ID
        # ====================================================

        run_id = _resolve_pipeline_run_id(
           document_id,
           version,
        )

        result["run_id"] = (
            run_id
        )

        # ====================================================
        # 4. ALREADY RAG READY?
        # ====================================================

        history = get_processing_history(
           document_id
        )

        already_ready = any(
           (
              row["version"] == version
              and row["stage"] == "rag_ready"
           )
           for row in history
        )

        if already_ready:

           ready_rows = [
             row
             for row in history
             if (
               row["version"] == version
               and row["stage"] == "rag_ready"
             )
        ]

           result["run_id"] = (
             ready_rows[-1]["run_id"]
           )

           result["status"] = (
             "already_rag_ready"
           )

           return result

        # ====================================================
        # 5. BRONZE INCREMENTAL
        # ====================================================

        if manifest_already_ingested(
            manifest_id
        ):

            bronze_result = {
                "document_id":
                    document_id,

                "manifest_id":
                    manifest_id,

                "status":
                    "already_ingested",

                "records":
                    0,
            }

        else:

            local_path = None

            try:

                local_path = (
                    download_to_temp(
                        storage_path
                    )
                )

                bronze_result = (
                    ingest_single_document(
                        document_id=
                            document_id,

                        manifest_id=
                            manifest_id,

                        file_name=
                            file_name,

                        local_file_path=
                            local_path,
                    )
                )

            finally:

                if local_path:

                    cleanup_temp_file(
                        local_path
                    )

        result["bronze"] = (
            bronze_result
        )

        _log_stage_once(
            document_id=
                document_id,

            version=
                version,

            run_id=
                run_id,

            stage=
                "bronze_ingested",

            status_detail=(
                "Bronze incremental hoàn tất. "
                f"manifest_id={manifest_id}; "
                f"status="
                f"{bronze_result['status']}; "
                f"records="
                f"{bronze_result['records']}."
            ),
        )

        # ====================================================
        # 6. SILVER INCREMENTAL
        # ====================================================

        silver_result = (
            transform_single_document(
                document_id=
                    document_id,

                manifest_id=
                    manifest_id,
            )
        )

        result["silver"] = (
            silver_result
        )

        # Silver transform phải tạo được passage,
        # hoặc manifest này đã được transform trước đó.

        if silver_result["status"] not in {
           "transformed",
           "already_transformed",
        }:

           raise RuntimeError(
              "Silver incremental không tạo được "
              "passage hợp lệ. "
              f"status={silver_result['status']}; "
              f"records={silver_result['records']}."
            )

        _log_stage_once(
            document_id=
                document_id,

            version=
                version,

            run_id=
                run_id,

            stage=
                "silver_cleaned",

            status_detail=(
                "Silver incremental hoàn tất. "
                f"manifest_id={manifest_id}; "
                f"status="
                f"{silver_result['status']}; "
                f"records="
                f"{silver_result['records']}."
            ),
        )

        # ====================================================
        # 7. SILVER QA
        # ====================================================

        qa_result = (
            check_single_document_quality(
                document_id=
                    document_id,

                manifest_id=
                    manifest_id,
            )
        )

        result["qa"] = (
            qa_result
        )

        # ====================================================
        # 8. QA FAILED
        # ====================================================

        if not qa_result["passed"]:

            _log_stage_once(
                document_id=
                    document_id,

                version=
                    version,

                run_id=
                    run_id,

                stage=
                    "failed",

                status_detail=(
                    "Silver QA FAILED. "
                    f"manifest_id={manifest_id}; "
                    f"checks="
                    f"{qa_result['checks']}"
                ),

                processed_by=
                    "qa",
            )

            result["status"] = (
                "failed"
            )

            result["error"] = (
                "Silver QA FAILED"
            )

            return result

        # ====================================================
        # 9. QA PASSED
        # ====================================================

        _log_stage_once(
            document_id=
                document_id,

            version=
                version,

            run_id=
                run_id,

            stage=
                "silver_qa_passed",

            status_detail=(
                "Silver QA PASS. "
                f"manifest_id={manifest_id}; "
                f"silver_count="
                f"{qa_result['silver_count']}; "
                f"empty="
                f"{qa_result['empty_cleaned']}; "
                f"short="
                f"{qa_result['short_passages']}; "
                f"duplicate="
                f"{qa_result['duplicate_cleaned']}."
            ),

            processed_by=
                "qa",
        )

        # ====================================================
        # 10. RAG READY
        # ====================================================

        _log_stage_once(
            document_id=
                document_id,

            version=
                version,

            run_id=
                run_id,

            stage=
                "rag_ready",

            status_detail=(
                "Silver QA đã PASS. "
                "Document/version sẵn sàng "
                "cho chunking, embedding "
                "và Qdrant."
            ),
        )

        result["status"] = (
            "rag_ready"
        )

        return result

    # ========================================================
    # PIPELINE ERROR
    # ========================================================

    except Exception as exc:

        error_message = (
            f"{type(exc).__name__}: "
            f"{exc}"
        )

        # Chỉ ghi failed nếu đã xác định
        # được version và run_id.
        if (
            version is not None
            and run_id is not None
        ):

            try:

                _log_stage_once(
                    document_id=
                        document_id,

                    version=
                        version,

                    run_id=
                        run_id,

                    stage=
                        "failed",

                    status_detail=(
                        "Pipeline exception: "
                        + error_message
                    ),

                    processed_by=
                        "pipeline",
                )

            except Exception:

                # Không để lỗi logging che mất
                # lỗi pipeline ban đầu.
                pass

        result["status"] = (
            "failed"
        )

        result["error"] = (
            error_message
        )

        return result