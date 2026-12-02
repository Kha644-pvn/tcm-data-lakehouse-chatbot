from qdrant_client import (
    QdrantClient,
)

from rag.config import (
    QDRANT_URL,
)


_client = None


def get_qdrant_client():
    """
    Khởi tạo Qdrant client một lần
    và tái sử dụng.
    """

    global _client

    if _client is None:

        _client = QdrantClient(
            url=QDRANT_URL,
        )

    return _client