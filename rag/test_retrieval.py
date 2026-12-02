from rag.retrieval import (
    semantic_search,
)


def main():

    print("=" * 70)
    print("SEMANTIC RETRIEVAL TEST")
    print("=" * 70)

    query = (
        "Triệu chứng của cảm phong hàn "
        "là gì?"
    )

    print()
    print(
        "QUERY:",
        query,
    )

    results = semantic_search(
        query_text=query,
        top_k=5,
    )

    if not results:
        raise RuntimeError(
            "Qdrant không trả về "
            "kết quả nào."
        )

    print()
    print(
        "Retrieved:",
        len(results),
    )

    required_fields = [
        "chunk_id",
        "passage_id",
        "document_id",
        "version",
        "manifest_id",
        "file_name",
        "page_or_section",
        "chunk_text",
    ]

    for result in results:

        for field in required_fields:

            if not result.get(field):

                raise RuntimeError(
                    f"Rank {result['rank']} "
                    f"thiếu lineage field: "
                    f"{field}"
                )

    print()
    print("=" * 70)
    print("TOP RESULTS")
    print("=" * 70)

    for result in results:

        print()
        print(
            f"[RANK {result['rank']}]"
        )

        print(
            "score:",
            round(
                result["score"],
                4,
            )
        )

        print(
            "chunk_id:",
            result["chunk_id"],
        )

        print(
            "passage_id:",
            result["passage_id"],
        )

        print(
            "document:",
            result["document_id"],
        )

        print(
            "version:",
            result["version"],
        )

        print(
            "manifest:",
            result["manifest_id"],
        )

        print(
            "file:",
            result["file_name"],
        )

        print(
            "page:",
            result["page_or_section"],
        )

        print(
            "chunk_index:",
            result["chunk_index"],
        )

        text = (
            result["chunk_text"]
        )

        print(
            "text:",
            text[:700],
        )

        print(
            "-" * 70
        )

    print()
    print("=" * 70)
    print(
        "SEMANTIC RETRIEVAL: PASS"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()