import requests

from rag.config import (
    API_BASE_URL,
)


def mark_rag_indexed(
    *,
    document_id: str,
    version: str,
    chunk_count: int,
    point_count: int,
):
    """
    Báo lại cho Lakehouse rằng
    document/version đã được index
    thành công vào Qdrant.
    """

    url = (
        f"{API_BASE_URL}"
        f"/rag-status/"
        f"{document_id}/indexed"
    )

    payload = {
        "version":
            version,

        "chunk_count":
            chunk_count,

        "point_count":
            point_count,
    }

    response = requests.post(
        url,
        json=payload,
        timeout=30,
    )

    response.raise_for_status()

    return response.json()