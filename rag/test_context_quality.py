from rag.context_builder import (
    build_context,
)

from rag.context_quality import (
    validate_context_package,
)


def main():

    print("=" * 70)
    print("RAG CONTEXT QUALITY TEST")
    print("=" * 70)

    query = (
        "Triệu chứng của cảm phong hàn "
        "là gì?"
    )

    # ==========================================================
    # 1. BUILD CONTEXT
    # ==========================================================

    package = build_context(
        query_text=query,
        top_k=3,
    )

    # ==========================================================
    # 2. VALIDATE
    # ==========================================================

    quality = (
        validate_context_package(
            package
        )
    )

    print()
    print(
        "Passed:",
        quality["passed"],
    )

    print(
        "Ready for LLM:",
        quality[
            "ready_for_llm"
        ],
    )

    print()
    print("METRICS")
    print("-" * 70)

    for key, value in (
        quality["metrics"].items()
    ):

        print(
            key,
            ":",
            value,
        )

    print()
    print("ISSUES")
    print("-" * 70)

    if quality["issues"]:

        for issue in quality[
            "issues"
        ]:

            print(
                "-",
                issue,
            )

    else:

        print(
            "No issues."
        )

    # ==========================================================
    # 3. FINAL ASSERTION
    # ==========================================================

    if not quality["passed"]:

        raise RuntimeError(
            "Context quality FAILED."
        )

    if not quality[
        "ready_for_llm"
    ]:

        raise RuntimeError(
            "Context chưa sẵn sàng "
            "cho LLM."
        )

    print()
    print("=" * 70)
    print(
        "RAG CONTEXT QUALITY: PASS"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()