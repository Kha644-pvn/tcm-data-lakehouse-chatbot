from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class ProcessingEvent(BaseModel):
    run_id: str
    version: str
    stage: str
    status_detail: Optional[str] = None
    created_at: datetime


class DocumentSummary(BaseModel):
    document_id: str
    title: str
    source_id: str
    doc_type: str
    version: str
    current_stage: Optional[str] = None


class PipelineTriggerResponse(BaseModel):
    document_id: str
    run_id: str
    message: str