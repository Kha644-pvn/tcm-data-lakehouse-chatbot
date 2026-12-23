from rag.retrieval import (
    semantic_search,
)

from rag.traceability import (
    trace_retrieval_result,
)


def normalize_id(value):
    """
    Chuẩn hóa ID để tránh lỗi so sánh
    do khác chữ hoa / chữ thường.
    """

    if value is None:
        return ""

    return str(
        value
    ).strip().upper()


def main():

    print("=" * 70)
    print("RAG TRACEABILITY TEST")
    print("=" * 70)

    # ==========================================================
    # 1. QUERY
    # ==========================================================

    query = (
        "Triệu chứng của cảm phong hàn "
        "là gì?"
    )

    print()
    print(
        "QUERY:",
        query,
    )

    # ==========================================================
    # 2. SEMANTIC RETRIEVAL
    # ==========================================================

    results = semantic_search(
        query_text=query,
        top_k=3,
    )

    if not results:

        raise RuntimeError(
            "Không có retrieval result."
        )

    top_result = results[0]

    print()
    print("=" * 70)
    print("TOP RETRIEVAL RESULT")
    print("=" * 70)

    print(
        "score:",
        round(
            top_result["score"],
            4,
        ),
    )

    print(
        "chunk_id:",
        top_result["chunk_id"],
    )

    print(
        "passage_id:",
        top_result["passage_id"],
    )

    print(
        "document_id:",
        top_result["document_id"],
    )

    print(
        "version:",
        top_result["version"],
    )

    print(
        "manifest_id:",
        top_result["manifest_id"],
    )

    print(
        "file_name:",
        top_result["file_name"],
    )

    print(
        "page:",
        top_result["page_or_section"],
    )

    print(
        "chunk_index:",
        top_result["chunk_index"],
    )

    print()

    print(
        "chunk_text:",
        top_result["chunk_text"][:500],
    )

    # ==========================================================
    # 3. TRACE BACK TO LAKEHOUSE
    # ==========================================================

    print()
    print("=" * 70)
    print("TRACE BACK TO LAKEHOUSE")
    print("=" * 70)

    trace = trace_retrieval_result(
        top_result
    )

    if not isinstance(
        trace,
        dict,
    ):

        raise RuntimeError(
            "Traceability API không trả về dict."
        )

    # ==========================================================
    # 4. READ TRACE SECTIONS
    # ==========================================================

    passage = trace.get(
        "passage",
        {},
    )

    document = trace.get(
        "document",
        {},
    )

    source = trace.get(
        "source",
        {},
    )

    integrity = trace.get(
        "integrity",
        {},
    )

    storage = trace.get(
        "storage",
        {},
    )

    version_history = trace.get(
        "version_history",
        {},
    )

    if not passage:

        raise RuntimeError(
            "Traceability response thiếu passage."
        )

    # ==========================================================
    # 5. PRINT TRACE RESULT
    # ==========================================================

    print()

    print("PASSAGE")
    print("-" * 70)

    print(
        "passage_id:",
        passage.get(
            "passage_id"
        ),
    )

    print(
        "document_id:",
        passage.get(
            "document_id"
        ),
    )

    print(
        "manifest_id:",
        passage.get(
            "manifest_id"
        ),
    )

    print(
        "version:",
        passage.get(
            "version"
        ),
    )

    print(
        "page_or_section:",
        passage.get(
            "page_or_section"
        ),
    )

    cleaned_text = str(
        passage.get(
            "cleaned_text",
            "",
        )
    )

    print(
        "cleaned_text:",
        cleaned_text[:500],
    )

    print()

    print("DOCUMENT")
    print("-" * 70)

    print(
        "document_id:",
        document.get(
            "document_id"
        ),
    )

    print(
        "title:",
        document.get(
            "title"
        ),
    )

    print()

    print("SOURCE")
    print("-" * 70)

    print(
        "file_name:",
        source.get(
            "file_name"
        ),
    )

    print(
        "source_url:",
        source.get(
            "source_url"
        ),
    )

    print(
        "license_status:",
        source.get(
            "license_status"
        ),
    )

    print()

    print("INTEGRITY")
    print("-" * 70)

    print(
        "sha256:",
        integrity.get(
            "file_hash_sha256"
        ),
    )

    print(
        "file_size_bytes:",
        integrity.get(
            "file_size_bytes"
        ),
    )

    print()

    print("STORAGE")
    print("-" * 70)

    print(
        "storage_path:",
        storage.get(
            "storage_path"
        ),
    )

    print(
        "bucket:",
        storage.get(
            "bucket"
        ),
    )

    print()

    print("VERSION HISTORY")
    print("-" * 70)

    print(
        "changed_note:",
        version_history.get(
            "changed_note"
        ),
    )

    print(
        "created_at:",
        version_history.get(
            "created_at"
        ),
    )

    # ==========================================================
    # 6. CROSS-CHECK: DOCUMENT ID
    # ==========================================================

    print()
    print("=" * 70)
    print("CROSS-CHECK")
    print("=" * 70)

    trace_document_id = (
        normalize_id(
            passage.get(
                "document_id"
            )
        )
    )

    result_document_id = (
        normalize_id(
            top_result.get(
                "document_id"
            )
        )
    )

    if (
        trace_document_id
        != result_document_id
    ):

        raise RuntimeError(
            "document_id không khớp: "
            f"Qdrant={result_document_id}, "
            f"Lakehouse={trace_document_id}"
        )

    print(
        "document_id:",
        "PASS",
    )

    # ==========================================================
    # 7. CROSS-CHECK: PASSAGE ID
    # ==========================================================

    trace_passage_id = (
        normalize_id(
            passage.get(
                "passage_id"
            )
        )
    )

    result_passage_id = (
        normalize_id(
            top_result.get(
                "passage_id"
            )
        )
    )

    if (
        trace_passage_id
        != result_passage_id
    ):

        raise RuntimeError(
            "passage_id không khớp: "
            f"Qdrant={result_passage_id}, "
            f"Lakehouse={trace_passage_id}"
        )

    print(
        "passage_id:",
        "PASS",
    )

    # ==========================================================
    # 8. CROSS-CHECK: MANIFEST ID
    # ==========================================================

    trace_manifest_id = (
        normalize_id(
            passage.get(
                "manifest_id"
            )
        )
    )

    result_manifest_id = (
        normalize_id(
            top_result.get(
                "manifest_id"
            )
        )
    )

    if (
        trace_manifest_id
        != result_manifest_id
    ):

        raise RuntimeError(
            "manifest_id không khớp: "
            f"Qdrant={result_manifest_id}, "
            f"Lakehouse={trace_manifest_id}"
        )

    print(
        "manifest_id:",
        "PASS",
    )

    # ==========================================================
    # 9. CROSS-CHECK: VERSION
    # ==========================================================

    trace_version = str(
        passage.get(
            "version",
            "",
        )
    ).strip()

    result_version = str(
        top_result.get(
            "version",
            "",
        )
    ).strip()

    if (
        trace_version
        != result_version
    ):

        raise RuntimeError(
            "version không khớp: "
            f"Qdrant={result_version}, "
            f"Lakehouse={trace_version}"
        )

    print(
        "version:",
        "PASS",
    )

    # ==========================================================
    # 10. CROSS-CHECK: PAGE
    # ==========================================================

    trace_page = str(
        passage.get(
            "page_or_section",
            "",
        )
    ).strip()

    result_page = str(
        top_result.get(
            "page_or_section",
            "",
        )
    ).strip()

    if (
        trace_page
        != result_page
    ):

        raise RuntimeError(
            "page_or_section không khớp: "
            f"Qdrant={result_page}, "
            f"Lakehouse={trace_page}"
        )

    print(
        "page_or_section:",
        "PASS",
    )

    # ==========================================================
    # 11. CROSS-CHECK: FILE NAME
    # ==========================================================

    trace_file_name = str(
        source.get(
            "file_name",
            "",
        )
    ).strip()

    result_file_name = str(
        top_result.get(
            "file_name",
            "",
        )
    ).strip()

    if (
        trace_file_name
        != result_file_name
    ):

        raise RuntimeError(
            "file_name không khớp: "
            f"Qdrant={result_file_name}, "
            f"Lakehouse={trace_file_name}"
        )

    print(
        "file_name:",
        "PASS",
    )

    # ==========================================================
    # 12. BASIC PROVENANCE CHECK
    # ==========================================================

    if not integrity.get(
        "file_hash_sha256"
    ):

        raise RuntimeError(
            "Traceability thiếu SHA-256."
        )

    print(
        "SHA-256:",
        "PASS",
    )

    if not storage.get(
        "storage_path"
    ):

        raise RuntimeError(
            "Traceability thiếu storage_path."
        )

    print(
        "storage_path:",
        "PASS",
    )

    # ==========================================================
    # 13. FINAL RESULT
    # ==========================================================

    print()
    print("=" * 70)
    print("TRACEABILITY TEST: PASS")
    print("=" * 70)

    print()
    print(
        "Qdrant retrieval đã truy ngược "
        "thành công về Lakehouse."
    )


if __name__ == "__main__":
    main()