from qdrant_client import models

from rag.clients.qdrant_client import (
    get_qdrant_client,
)

from rag.config import (
    QDRANT_COLLECTION_NAME,
)


KEYWORD_INDEX_FIELDS = [
    "document_id",
    "version",
    "manifest_id",
    "passage_id",
]


def create_payload_indexes():
    """
    Tạo payload indexes phục vụ
    filtered semantic search.
    """

    client = get_qdrant_client()

    for field_name in KEYWORD_INDEX_FIELDS:

        print(
            f"Creating payload index: "
            f"{field_name}"
        )

        client.create_payload_index(
            collection_name=
                QDRANT_COLLECTION_NAME,

            field_name=
                field_name,

            field_schema=
                models.PayloadSchemaType.KEYWORD,

            wait=True,
        )

    return get_payload_schema()


def get_payload_schema():

    client = get_qdrant_client()

    info = client.get_collection(
        collection_name=
            QDRANT_COLLECTION_NAME
    )

    return info.payload_schema