from fastapi import (
    APIRouter,
    HTTPException,
)

from pydantic import (
    BaseModel,
    Field,
)
from api.routers.source_scope import require_active_source

from api.services.processing_log_service import (
    append_processing_log,
    get_processing_history,
)


router = APIRouter(
    prefix="/rag-status",
    tags=["RAG Status"],
)


class RagIndexedRequest(BaseModel):

    version: str

    chunk_count: int = Field(
        ge=0
    )

    point_count: int = Field(
        ge=0
    )


@router.post(
    "/{document_id}/indexed"
)
def mark_rag_indexed(
    document_id: str,
    request: RagIndexedRequest,
):
    """
    Ghi nhận document/version
    đã được index thành công vào Qdrant.

    Chỉ cho phép nếu trước đó
    document/version đã rag_ready.
    """

    document_id = require_active_source(document_id)
    history = get_processing_history(
        document_id
    )

    version_history = [
        row
        for row in history
        if row.get("version")
        == request.version
    ]

    if not version_history:

        raise HTTPException(
            status_code=404,
            detail=(
                "Không tìm thấy processing "
                f"history cho {document_id} "
                f"{request.version}."
            ),
        )

    # ==========================================
    # Tìm rag_ready gần nhất
    # ==========================================

    rag_ready_events = [
        row
        for row in version_history
        if row.get("stage")
        == "rag_ready"
    ]

    if not rag_ready_events:

        raise HTTPException(
            status_code=409,
            detail=(
                f"{document_id} "
                f"{request.version} "
                "chưa rag_ready."
            ),
        )

    latest_rag_ready = (
        rag_ready_events[-1]
    )

    run_id = latest_rag_ready[
        "run_id"
    ]

    # ==========================================
    # Idempotency
    # ==========================================

    already_indexed = any(
        row.get("run_id") == run_id
        and row.get("stage")
        == "rag_indexed"
        for row in version_history
    )

    if already_indexed:

        return {
            "status":
                "already_indexed",

            "document_id":
                document_id,

            "version":
                request.version,

            "run_id":
                run_id,

            "chunk_count":
                request.chunk_count,

            "point_count":
                request.point_count,
        }

    # ==========================================
    # Log rag_indexed
    # ==========================================

    append_processing_log(
        document_id=
            document_id,

        run_id=
            run_id,

        version=
            request.version,

        stage=
            "rag_indexed",

        status_detail=(
            "RAG indexing completed: "
            f"{request.chunk_count} chunks, "
            f"{request.point_count} "
            "Qdrant points."
        ),

        processed_by=
            "rag_pipeline",
    )

    return {
        "status":
            "indexed",

        "document_id":
            document_id,

        "version":
            request.version,

        "run_id":
            run_id,

        "chunk_count":
            request.chunk_count,

        "point_count":
            request.point_count,
    }
