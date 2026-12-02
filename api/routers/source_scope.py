"""Apply the manifest's retirement status to document endpoints."""
from fastapi import HTTPException

from api.services.manifest_service import retired_source_ids


def require_active_source(document_id: str) -> str:
    document_id = document_id.strip().upper()
    if document_id in retired_source_ids():
        raise HTTPException(status_code=404, detail=f"Nguồn {document_id} đã được rút khỏi tập tài liệu.")
    return document_id
