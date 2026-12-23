import requests

from rag.config import (
    API_BASE_URL,
)


def get_passage_traceability(
    document_id: str,
    passage_id: str,
):
    """
    Truy ngược từ passage được Qdrant tìm thấy
    về provenance trong Lakehouse.
    """

    url = (
        f"{API_BASE_URL}"
        f"/sources/{document_id}"
        f"/traceability/{passage_id}"
    )

    response = requests.get(
        url,
        timeout=30,
    )

    response.raise_for_status()

    return response.json()


def trace_retrieval_result(
    result: dict,
):
    """
    Nhận một retrieval result từ Qdrant
    và gọi API traceability tương ứng.
    """

    document_id = result.get(
        "document_id"
    )

    passage_id = result.get(
        "passage_id"
    )

    if not document_id:
        raise ValueError(
            "Retrieval result thiếu document_id."
        )

    if not passage_id:
        raise ValueError(
            "Retrieval result thiếu passage_id."
        )

    trace = get_passage_traceability(
        document_id=document_id,
        passage_id=passage_id,
    )

    return trace