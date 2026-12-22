from fastapi import FastAPI
from api.routers.rag_answer import router as rag_answer_router
from api.routers import (
    agentic_rag,
    documents,
    processing,
    sources,
    handoff,
    rag_status,
    rag_search,
)

app = FastAPI(
    title="YHCT Data Lakehouse API",
    version="0.1.0",
)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "yhct-data-api",
    }


app.include_router(documents.router)
app.include_router(processing.router)
app.include_router(sources.router)
app.include_router(handoff.router)
app.include_router(rag_status.router)
app.include_router(rag_search.router)
app.include_router(rag_answer_router)
app.include_router(agentic_rag.router)
