from fastapi import (
    APIRouter,
    BackgroundTasks,
    HTTPException,
    status,
)
from api.routers.source_scope import require_active_source
from api.services.processing_log_service import (
    get_current_processing_status,
    get_processing_history,
)
from api.services.ingestion_service import (
    run_document_pipeline,
)


router = APIRouter(
    prefix="/processing",
    tags=["processing"],
)

def _run_pipeline_background(
    document_id: str,
):
    """
    Background task wrapper.

    Không nhận DB connection từ HTTP request.
    run_document_pipeline() tự mở các connection
    và resource cần thiết.
    """

    result = run_document_pipeline(
        document_id
    )

    # Hiện tại print để tiện quan sát
    # khi phát triển/demo.
    print(
        "[BACKGROUND PIPELINE]",
        document_id,
        "->",
        result.get("status"),
    )


@router.get("/{document_id}/status")
def get_status(
    document_id: str,
):

    document_id = require_active_source(document_id)

    history = get_processing_history(
        document_id
    )

    if not history:

        raise HTTPException(
            status_code=404,
            detail=(
                f"Không tìm thấy processing history "
                f"cho {document_id}"
            ),
        )

    current = (
        get_current_processing_status(
            document_id
        )
    )

    return {
        "document_id":
            document_id,

        "current_stage":
            current["stage"],

        "current_version":
            current["version"],

        "current_run_id":
            current["run_id"],

        "history":
            history,
    }

@router.post(
    "/{document_id}/run-pipeline",
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_pipeline(
    document_id: str,
    background_tasks: BackgroundTasks,
):
    """
    Kích hoạt pipeline incremental trong background.

    API trả HTTP 202 ngay,
    pipeline tiếp tục chạy sau khi response được gửi.
    """

    document_id = require_active_source(document_id)

    # ========================================================
    # 1. DOCUMENT PHẢI CÓ PROCESSING HISTORY
    # ========================================================

    history = get_processing_history(
        document_id
    )

    if not history:

        raise HTTPException(
            status_code=404,
            detail=(
                f"Không tìm thấy processing history "
                f"cho {document_id}. "
                "Hãy upload document trước."
            ),
        )

    # ========================================================
    # 2. CURRENT STATUS
    # ========================================================

    current = (
        get_current_processing_status(
            document_id
        )
    )

    # Nếu đã RAG ready thì không cần schedule lại.
    if (
        current
        and current["stage"]
        == "rag_ready"
    ):

        return {
            "document_id":
                document_id,

            "status":
                "already_rag_ready",

            "current_version":
                current["version"],

            "current_stage":
                current["stage"],

            "run_id":
                current["run_id"],

            "message":
                (
                    "Document/version hiện tại "
                    "đã sẵn sàng cho RAG. "
                    "Không kích hoạt pipeline lại."
                ),
        }

    # ========================================================
    # 3. SCHEDULE BACKGROUND TASK
    # ========================================================

    background_tasks.add_task(
        _run_pipeline_background,
        document_id,
    )

    return {
        "document_id":
            document_id,

        "status":
            "accepted",

        "current_version":
            current["version"]
            if current
            else None,

        "current_stage":
            current["stage"]
            if current
            else None,

        "run_id":
            current["run_id"]
            if current
            else None,

        "message":
            (
                "Pipeline đã được đưa vào "
                "background task. "
                "Theo dõi bằng endpoint "
                f"/processing/{document_id}/status."
            ),
    }
