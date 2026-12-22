"""Parallel Agentic RAG endpoints and isolated dialogue sessions."""
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException

from api.routers.rag_answer import RagAnswerRequest, SessionToken, run_answer
from rag.agentic_service import answer_agentic
from rag.session_store import SessionCapacity, SessionStore

router = APIRouter(prefix="/agentic-rag", tags=["Agentic RAG"])
sessions = SessionStore()


class AgenticAnswerRequest(RagAnswerRequest):
    web_fallback: bool = False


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
def generate_agentic_answer(request: AgenticAnswerRequest):
    return run_answer(request, sessions, partial(answer_agentic, web_fallback=request.web_fallback))
