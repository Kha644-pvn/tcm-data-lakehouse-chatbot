from rag.indexing import (
    index_single_document,
)

from rag.clients.qdrant_client import (
    get_qdrant_client,
)

from rag.config import (
    QDRANT_COLLECTION_NAME,
)


def main():

    print("=" * 70)
    print("INCREMENTAL INDEXING TEST")
    print("=" * 70)

    document_id = "SRC-11"
    version = "v1.0"

    client = get_qdrant_client()

    before = client.get_collection(
        collection_name=
            QDRANT_COLLECTION_NAME
    )

    before_count = (
        before.points_count
    )

    print()
    print(
        "Points before:",
        before_count,
    )

    result = index_single_document(
        document_id=document_id,
        version=version,
    )

    after = client.get_collection(
        collection_name=
            QDRANT_COLLECTION_NAME
    )

    after_count = (
        after.points_count
    )

    print()
    print("=" * 70)
    print("RESULT")
    print("=" * 70)

    print(
        "Document:",
        result["document_id"],
    )

    print(
        "Version:",
        result["version"],
    )

    print(
        "Passages:",
        result["passages"],
    )

    print(
        "Chunks:",
        result["chunks"],
    )

    print(
        "Upserted:",
        result["upserted"],
    )

    print(
        "Points before:",
        before_count,
    )

    print(
        "Points after:",
        after_count,
    )

    # Vì SRC-11 đã index trước đó,
    # chạy incremental lại phải giữ
    # nguyên tổng số point.
    if (
        before_count
        != after_count
    ):

        raise RuntimeError(
            "Incremental indexing tạo "
            "duplicate point."
        )

    print()
    print("=" * 70)
    print(
        "INCREMENTAL INDEXING: PASS"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()