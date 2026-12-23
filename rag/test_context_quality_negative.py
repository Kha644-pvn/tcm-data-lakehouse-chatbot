from rag.context_builder import (
    build_context,
)

from rag.context_quality import (
    validate_context_package,
)


def main():

    print("=" * 70)
    print("RAG CONTEXT QUALITY NEGATIVE TEST")
    print("=" * 70)

    # ----------------------------------------------------------
    # Dùng document_id không tồn tại trong Qdrant
    # để bắt buộc retrieval trả 0 kết quả.
    # ----------------------------------------------------------

    package = build_context(
        query_text=(
            "Triệu chứng của cảm phong hàn "
            "là gì?"
        ),
        top_k=3,
        document_id="SRC-NOT-EXIST",
    )

    print()
    print(
        "Result count:",
        package["result_count"],
    )

    print(
        "Context:",
        repr(
            package["context"]
        ),
    )

    # ----------------------------------------------------------
    # Quality Gate
    # ----------------------------------------------------------

    quality = validate_context_package(
        package
    )

    print()
    print(
        "Passed:",
        quality["passed"],
    )

    print(
        "Ready for LLM:",
        quality["ready_for_llm"],
    )

    print()
    print("ISSUES")
    print("-" * 70)

    for issue in quality["issues"]:

        print(
            "-",
            issue,
        )

    # ----------------------------------------------------------
    # Assertions
    # ----------------------------------------------------------

    if package["result_count"] != 0:

        raise RuntimeError(
            "Expected 0 retrieval results."
        )

    if quality["passed"]:

        raise RuntimeError(
            "Quality Gate đáng lẽ phải FAILED."
        )

    if quality["ready_for_llm"]:

        raise RuntimeError(
            "Context rỗng không được "
            "ready_for_llm=True."
        )

    print()
    print("=" * 70)
    print(
        "NEGATIVE QUALITY TEST: PASS"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()