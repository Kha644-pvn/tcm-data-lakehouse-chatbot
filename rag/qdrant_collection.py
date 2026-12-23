from qdrant_client.models import (
    Distance,
    VectorParams,
)

from rag.clients.qdrant_client import (
    get_qdrant_client,
)

from rag.config import (
    QDRANT_COLLECTION_NAME,
    EMBEDDING_DIMENSION,
)


def collection_exists() -> bool:
    """
    Kiểm tra collection RAG đã tồn tại chưa.
    """

    client = get_qdrant_client()

    collections = (
        client.get_collections()
    )

    names = [
        item.name
        for item
        in collections.collections
    ]

    return (
        QDRANT_COLLECTION_NAME
        in names
    )


def create_collection():
    """
    Tạo collection Qdrant cho RAG chunks.

    Không recreate nếu collection
    đã tồn tại.
    """

    client = get_qdrant_client()

    if collection_exists():

        return {
            "status":
                "already_exists",

            "collection":
                QDRANT_COLLECTION_NAME,
        }

    client.create_collection(
        collection_name=
            QDRANT_COLLECTION_NAME,

        vectors_config=
            VectorParams(
                size=
                    EMBEDDING_DIMENSION,

                distance=
                    Distance.COSINE,
            ),
    )

    return {
        "status":
            "created",

        "collection":
            QDRANT_COLLECTION_NAME,
    }


def get_collection_info():
    """
    Đọc thông tin collection sau khi tạo.
    """

    client = get_qdrant_client()

    return client.get_collection(
        collection_name=
            QDRANT_COLLECTION_NAME
    )