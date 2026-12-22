"""Separate endpoint: does not modify existing /rag/search or /rag/context."""
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from rag.answer_service import answer_question
from rag.config import MAX_HISTORY_CHARS, MAX_HISTORY_MESSAGES, history_size
from rag.conversation import HistoryMessage
from rag.ollama_client import OllamaUnavailable
from rag.session_store import SESSION_TOKEN_PATTERN, SessionBusy, SessionCapacity, SessionExpired, SessionStore

router = APIRouter(prefix="/rag", tags=["RAG Answer Generation"])
sessions = SessionStore()
SessionToken = Annotated[str, StringConstraints(pattern=SESSION_TOKEN_PATTERN)]


class RagAnswerRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    method: Literal["dense", "hybrid"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=10)
    document_id: Optional[str] = None
    document_ids: Optional[list[str]] = None
    version: Optional[str] = None
    manifest_id: Optional[str] = None
    passage_id: Optional[str] = None
    session_id: SessionToken | None = None
    history: list[HistoryMessage] | None = Field(
        default=None, max_length=MAX_HISTORY_MESSAGES,
        description=f"Các lượt trước, từ cũ tới mới. Tối đa {MAX_HISTORY_CHARS} ký tự JSON thu gọn.",
    )

    @field_validator("history", mode="before")
    @classmethod
    def validate_history_size(cls, value):
        if isinstance(value, list) and history_size(value) > MAX_HISTORY_CHARS:
            raise ValueError(f"history vượt quá {MAX_HISTORY_CHARS} ký tự.")
        return value

    @model_validator(mode="after")
    def validate_history_or_session(self):
        if self.session_id is not None and self.history is not None:
            raise ValueError("Gửi session_id hoặc history.")
        return self


@router.post("/sessions", status_code=201)
def create_session():
    try:
        return {"session_id": sessions.create()}
    except SessionCapacity:
        raise HTTPException(status_code=503, detail="Bộ nhớ hội thoại đang bận. Thử lại sau.") from None


@router.delete("/session", status_code=204)
def clear_session(session_id: Annotated[SessionToken, Header(alias="X-YHCT-Session")]):
    sessions.clear(session_id)


@router.post("/answer")
def generate_rag_answer(request: RagAnswerRequest):
    return run_answer(request, sessions, answer_question)


def run_answer(request: RagAnswerRequest, store: SessionStore, answerer):
    if not request.query.strip():
        raise HTTPException(status_code=400, detail="Query không được rỗng.")
    options = {
        "method": request.method, "top_k": request.top_k,
        "document_id": request.document_id, "document_ids": request.document_ids,
        "version": request.version, "manifest_id": request.manifest_id, "passage_id": request.passage_id,
    }
    try:
        if request.session_id is not None:
            with store.use(request.session_id) as dialogue:
                return dialogue.respond(request.query, answerer, **options)
        return answerer(
            query_text=request.query, history=request.history, **options,
        )
    except SessionExpired:
        raise HTTPException(status_code=410, detail="Phiên đã hết hạn. Hãy bắt đầu hội thoại mới.") from None
    except SessionBusy:
        raise HTTPException(status_code=409, detail="Phiên đang xử lý một câu hỏi.") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OllamaUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        # Avoid returning arbitrary raw internal details from the server.
        raise HTTPException(
            status_code=500,
            detail="RAG answer generation failed; xem server log để chẩn đoán.",
        ) from exc
