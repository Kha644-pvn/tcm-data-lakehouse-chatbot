from typing import Literal, Optional

from fastapi import (
    APIRouter,
    HTTPException,
)

from pydantic import (
    BaseModel,
    Field,
)

from rag.hybrid_service import (
    search_chunks,
)

from rag.context_builder import (
    build_context,
)

from rag.context_quality import (
    validate_context_package,
)


router = APIRouter(
    prefix="/rag",
    tags=["RAG Retrieval"],
)


class RagSearchRequest(BaseModel):

    method: Literal["dense", "hybrid"] = "dense"

    document_ids: Optional[list[str]] = None

    query: str = Field(
        min_length=1
    )

    top_k: int = Field(
        default=5,
        ge=1,
        le=20,
    )

    document_id: Optional[str] = None

    version: Optional[str] = None

    manifest_id: Optional[str] = None

    passage_id: Optional[str] = None


@router.post("/search")
def search_rag(
    request: RagSearchRequest,
):
    """
    Semantic retrieval endpoint.

    query
    -> embedding
    -> Qdrant
    -> optional metadata filter
    -> top-k chunks + lineage
    """

    try:

        results = search_chunks(
            method=request.method,
            query_text=request.query,
            top_k=request.top_k,
            document_id=request.document_id,
            version=request.version,
            manifest_id=request.manifest_id,
            passage_id=request.passage_id,
            document_ids=request.document_ids,
        )

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:

        raise HTTPException(
            status_code=500,
            detail=(
                "RAG retrieval failed: "
                f"{exc}"
            ),
        ) from exc

    return {
        "method": request.method,

        "query":
            request.query,

        "top_k":
            request.top_k,

        "filters": {
            "document_ids": request.document_ids,
            "document_id":
                request.document_id,

            "version":
                request.version,

            "manifest_id":
                request.manifest_id,

            "passage_id":
                request.passage_id,
        },

        "result_count":
            len(results),

        "results":
            results,
    }

class RagContextRequest(BaseModel):

    method: Literal["dense", "hybrid"] = "dense"

    document_ids: Optional[list[str]] = None

    passage_id: Optional[str] = None

    query: str = Field(
        min_length=1
    )

    top_k: int = Field(
        default=5,
        ge=1,
        le=20,
    )

    document_id: Optional[str] = None
    version: Optional[str] = None
    manifest_id: Optional[str] = None

@router.post("/context")
def build_rag_context(
    request: RagContextRequest,
):
    """
    Build RAG context for LLM handoff.

    query
    -> retrieval
    -> context builder
    -> context + source metadata
    """

    try:

        result = build_context(
            method=request.method,
            query_text=request.query,
            top_k=request.top_k,
            document_id=request.document_id,
            version=request.version,
            manifest_id=request.manifest_id,
            passage_id=request.passage_id,
            document_ids=request.document_ids,
        )

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:

        raise HTTPException(
            status_code=500,
            detail=(
                "RAG context building failed: "
                f"{exc}"
            ),
        ) from exc

    quality = validate_context_package(result)
    return {
        **result,

        "quality": {
            "passed":
                quality["passed"],

            "ready_for_llm":
                quality[
                    "ready_for_llm"
                ],

            "issues":
                quality["issues"],

            "metrics":
                quality["metrics"],
        },
    }