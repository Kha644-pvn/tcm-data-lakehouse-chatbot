from rag.clients.handoff_client import (
    get_all_rag_ready_passages,
)

from rag.chunking import (
    chunk_passages,
)


def main():

    print("=" * 70)
    print("RAG CHUNKING TEST")
    print("=" * 70)

    passages = (
        get_all_rag_ready_passages()
    )

    chunks = chunk_passages(
        passages
    )

    print()
    print(
        "Total passages:",
        len(passages),
    )

    print(
        "Total chunks   :",
        len(chunks),
    )

    # ==============================================
    # Validate chunk IDs
    # ==============================================

    chunk_ids = [
        chunk["chunk_id"]
        for chunk in chunks
    ]

    duplicate_chunk_ids = (
        len(chunk_ids)
        - len(set(chunk_ids))
    )

    print(
        "Duplicate IDs  :",
        duplicate_chunk_ids,
    )

    if duplicate_chunk_ids != 0:

        raise RuntimeError(
            "Phát hiện duplicate chunk_id."
        )

    # ==============================================
    # Validate lineage
    # ==============================================

    required_fields = [
        "chunk_id",
        "passage_id",
        "document_id",
        "version",
        "manifest_id",
        "file_name",
        "page_or_section",
        "chunk_index",
        "chunk_text",
    ]

    for chunk in chunks:

        for field in required_fields:

            if (
                field != "chunk_index"
                and not chunk.get(field)
            ):

                raise RuntimeError(
                    f"{chunk.get('chunk_id')}: "
                    f"thiếu {field}"
                )

    print(
        "Lineage        : PASS"
    )

    # ==============================================
    # Sample
    # ==============================================

    print()
    print("=" * 70)
    print("SAMPLE CHUNKS")
    print("=" * 70)

    for chunk in chunks[:5]:

        print()

        print(
            "chunk_id:",
            chunk["chunk_id"],
        )

        print(
            "passage_id:",
            chunk["passage_id"],
        )

        print(
            "document:",
            chunk["document_id"],
        )

        print(
            "version:",
            chunk["version"],
        )

        print(
            "manifest:",
            chunk["manifest_id"],
        )

        print(
            "page:",
            chunk["page_or_section"],
        )

        print(
            "chunk_index:",
            chunk["chunk_index"],
        )

        print(
            "length:",
            len(
                chunk["chunk_text"]
            ),
        )

        print(
            "text:",
            chunk["chunk_text"][:300],
        )

    print()
    print("=" * 70)
    print("CHUNKING TEST: PASS")
    print("=" * 70)


if __name__ == "__main__":
    main()