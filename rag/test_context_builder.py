from rag.context_builder import (
    build_context,
)


def main():

    print("=" * 70)
    print("RAG CONTEXT BUILDER TEST")
    print("=" * 70)

    query = (
        "Triệu chứng của cảm phong hàn "
        "là gì?"
    )

    result = build_context(
        query_text=query,
        top_k=3,
    )

    if (
        result["result_count"]
        == 0
    ):

        raise RuntimeError(
            "Không tạo được context."
        )

    print()
    print(
        "Query:",
        result["query"],
    )

    print(
        "Sources:",
        result["result_count"],
    )

    print()
    print("=" * 70)
    print("CONTEXT")
    print("=" * 70)

    print(
        result["context"]
    )

    print()
    print("=" * 70)
    print("SOURCE METADATA")
    print("=" * 70)

    for source in result[
        "sources"
    ]:

        print()
        print(
            source["source_label"]
        )

        print(
            "document:",
            source["document_id"],
        )

        print(
            "version:",
            source["version"],
        )

        print(
            "passage:",
            source["passage_id"],
        )

        print(
            "page:",
            source["page_or_section"],
        )

    # ------------------------------------------
    # Validate source labels
    # ------------------------------------------

    for index in range(
        1,
        result["result_count"] + 1,
    ):

        label = (
            f"[SOURCE-{index}]"
        )

        if (
            label
            not in result["context"]
        ):

            raise RuntimeError(
                f"Context thiếu {label}"
            )

    print()
    print("=" * 70)
    print(
        "RAG CONTEXT BUILDER: PASS"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()