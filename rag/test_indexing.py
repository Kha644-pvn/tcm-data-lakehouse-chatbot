from rag.indexing import (
    index_all_rag_ready,
)

from rag.clients.qdrant_client import (
    get_qdrant_client,
)

from rag.config import (
    QDRANT_COLLECTION_NAME,
)


def main():

    print("=" * 70)
    print("RAG INDEXING TEST")
    print("=" * 70)

    client = get_qdrant_client()

    before = client.get_collection(
        collection_name=
            QDRANT_COLLECTION_NAME
    )

    print()
    print(
        "Points before:",
        before.points_count,
    )

    result = (
        index_all_rag_ready()
    )

    after = client.get_collection(
        collection_name=
            QDRANT_COLLECTION_NAME
    )

    print()
    print("=" * 70)
    print("INDEXING RESULT")
    print("=" * 70)

    print(
        "Passages:",
        result["passages"],
    )

    print(
        "Chunks:",
        result["chunks"],
    )

    print(
        "Points generated:",
        result["points"],
    )

    print(
        "Points upserted:",
        result["upserted"],
    )

    print(
        "Qdrant points:",
        after.points_count,
    )

    if (
        result["chunks"]
        != result["points"]
    ):

        raise RuntimeError(
            "Chunk count != point count."
        )

    if (
        result["points"]
        != result["upserted"]
    ):

        raise RuntimeError(
            "Có point chưa được upsert."
        )

    if (
        after.points_count
        < result["points"]
    ):

        raise RuntimeError(
            "Qdrant thiếu point."
        )

    print()
    print("=" * 70)
    print("RAG INDEXING: PASS")
    print("=" * 70)


if __name__ == "__main__":
    main()