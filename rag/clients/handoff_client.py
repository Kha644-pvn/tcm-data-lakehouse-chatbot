from urllib.parse import urlencode

import requests

from rag.config import API_BASE_URL


def get_rag_ready_documents():
    """
    Lấy danh sách document/version đã được
    Lakehouse đánh dấu rag_ready.
    """

    url = f"{API_BASE_URL}/handoff/rag-ready"

    response = requests.get(
        url,
        timeout=30,
    )

    response.raise_for_status()

    data = response.json()

    return data.get(
        "documents",
        [],
    )


def get_silver_passages(
    document_id: str,
    version: str,
):
    """
    Lấy toàn bộ Silver passages của đúng
    document/version đã rag_ready.
    """

    query = urlencode(
        {
            "version": version,
        }
    )

    url = (
        f"{API_BASE_URL}"
        f"/sources/{document_id}"
        f"/silver-passages?{query}"
    )

    response = requests.get(
        url,
        timeout=60,
    )

    response.raise_for_status()

    return response.json()


def get_all_rag_ready_passages():
    """
    Lấy passages của tất cả document/version
    hiện đã được bàn giao cho RAG.

    Giữ nguyên lineage metadata từ Lakehouse.
    """

    documents = get_rag_ready_documents()

    all_passages = []

    for document in documents:

        document_id = document["document_id"]
        version = document["version"]

        result = get_silver_passages(
            document_id=document_id,
            version=version,
        )

        passages = result.get(
            "passages",
            [],
        )

        for passage in passages:

            passage["version"] = version

            all_passages.append(
                passage
            )

    return all_passages