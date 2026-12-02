from rag.retrieval import (
    semantic_search,
)


def main():

    print("=" * 70)
    print("FILTERED SEMANTIC RETRIEVAL TEST")
    print("=" * 70)

    query = (
        "Triệu chứng của cảm phong hàn "
        "là gì?"
    )

    target_document = (
        "SRC-10"
    )

    target_version = (
        "v2.0"
    )

    print()
    print(
        "Query:",
        query,
    )

    print(
        "Filter document:",
        target_document,
    )

    print(
        "Filter version:",
        target_version,
    )

    # ==========================================
    # 1. FILTERED SEARCH
    # ==========================================

    results = semantic_search(
        query_text=query,
        top_k=5,
        document_id=
            target_document,
        version=
            target_version,
    )

    if not results:

        raise RuntimeError(
            "Filtered search không "
            "trả về kết quả."
        )

    print()
    print(
        "Retrieved:",
        len(results),
    )

    print()
    print("=" * 70)
    print("RESULTS")
    print("=" * 70)

    # ==========================================
    # 2. VALIDATE RESULTS
    # ==========================================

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
            ),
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
            "passage:",
            result["passage_id"],
        )

        print(
            "page:",
            result["page_or_section"],
        )

        print(
            "text:",
            str(
                result["chunk_text"]
            )[:400],
        )

        print(
            "-" * 70
        )

        # ======================================
        # Document validation
        # ======================================

        if (
            result["document_id"]
            != target_document
        ):

            raise RuntimeError(
                "Filter document_id FAILED: "
                f"nhận được "
                f"{result['document_id']}"
            )

        # ======================================
        # Version validation
        # ======================================

        if (
            result["version"]
            != target_version
        ):

            raise RuntimeError(
                "Filter version FAILED: "
                f"nhận được "
                f"{result['version']}"
            )

    # ==========================================
    # 3. FINAL
    # ==========================================

    print()
    print("=" * 70)

    print(
        "DOCUMENT FILTER: PASS"
    )

    print(
        "VERSION FILTER: PASS"
    )

    print(
        "FILTERED RETRIEVAL: PASS"
    )

    print("=" * 70)


if __name__ == "__main__":
    main()