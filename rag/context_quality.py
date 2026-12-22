import re

REQUIRED_SOURCE_FIELDS = [
    "source_label",
    "score",
    "chunk_id",
    "passage_id",
    "document_id",
    "version",
    "manifest_id",
    "file_name",
    "page_or_section",
]


def validate_context_package(
    context_package: dict,
):
    """
    Kiểm tra context package trước khi
    bàn giao cho LLM.

    Không đánh giá medical correctness.
    Chỉ đánh giá tính đầy đủ và nhất quán
    của retrieval context.
    """

    issues = []

    # ==========================================================
    # 1. BASIC STRUCTURE
    # ==========================================================

    if not isinstance(
        context_package,
        dict,
    ):
        raise ValueError(
            "context_package phải là dict."
        )

    query = str(
        context_package.get(
            "query",
            "",
        )
    ).strip()

    context = str(
        context_package.get(
            "context",
            "",
        )
    ).strip()

    sources = context_package.get(
        "sources",
        [],
    )

    result_count = context_package.get(
        "result_count",
        0,
    )

    # ==========================================================
    # 2. QUERY
    # ==========================================================

    if not query:

        issues.append(
            "Query rỗng."
        )

    # ==========================================================
    # 3. RESULT COUNT
    # ==========================================================

    if result_count <= 0:

        issues.append(
            "Không có retrieval result."
        )

    if (
        result_count
        != len(sources)
    ):

        issues.append(
            "result_count không khớp "
            "số source."
        )

    # ==========================================================
    # 4. CONTEXT
    # ==========================================================

    if not context:

        issues.append(
            "Context rỗng."
        )

    # ==========================================================
    # 5. SOURCE METADATA
    # ==========================================================

    chunk_ids = []

    source_labels = []

    scores = []

    score_types = set()

    for index, source in enumerate(
        sources,
        start=1,
    ):

        is_web = source.get("source_kind") == "web"
        required_fields = ("source_label", "score", "chunk_id", "pmid", "title", "url") if is_web else REQUIRED_SOURCE_FIELDS
        if is_web:
            pmid = str(source.get("pmid", ""))
            if not re.fullmatch(r"[0-9]{1,12}", pmid) or source.get("url") != f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/":
                issues.append(f"SOURCE-{index} có liên kết PubMed không hợp lệ.")
        for field in required_fields:

            value = source.get(
                field
            )

            if (
                value is None
                or str(value).strip() == ""
            ):

                issues.append(
                    f"SOURCE-{index} "
                    f"thiếu field: {field}"
                )

        chunk_id = source.get(
            "chunk_id"
        )

        if chunk_id:

            chunk_ids.append(
                str(chunk_id)
            )

        source_label = source.get(
            "source_label"
        )

        if source_label:

            source_labels.append(
                str(source_label)
            )

        score_types.add(
            str(source.get("score_type") or "unspecified")
        )

        score = source.get(
            "score"
        )

        try:

            score = float(
                score
            )

            scores.append(
                score
            )

        except (
            TypeError,
            ValueError,
        ):

            issues.append(
                f"SOURCE-{index} "
                "có score không hợp lệ."
            )

    if len(score_types) > 1:
        issues.append("Context trộn nhiều loại score, không thể so sánh trực tiếp.")

    # ==========================================================
    # 6. DUPLICATE CHECK
    # ==========================================================

    if (
        len(chunk_ids)
        != len(set(chunk_ids))
    ):

        issues.append(
            "Có duplicate chunk_id "
            "trong context."
        )

    if (
        len(source_labels)
        != len(set(source_labels))
    ):

        issues.append(
            "Có duplicate source_label."
        )

    # ==========================================================
    # 7. SOURCE LABEL CONSISTENCY
    # ==========================================================

    for index in range(
        1,
        len(sources) + 1,
    ):

        expected_label = (
            f"SOURCE-{index}"
        )

        if expected_label not in (
            source_labels
        ):

            issues.append(
                f"Thiếu {expected_label}."
            )

        if (
            f"[{expected_label}]"
            not in context
        ):

            issues.append(
                f"Context thiếu "
                f"[{expected_label}]."
            )

    # ==========================================================
    # 8. METRICS
    # ==========================================================

    metrics = {
        "score_type": next(iter(score_types)) if len(score_types) == 1 else ("mixed" if score_types else None),
        "source_count":
            len(sources),

        "context_chars":
            len(context),

        "unique_chunks":
            len(
                set(chunk_ids)
            ),

        "min_score":
            min(scores)
            if scores
            else None,

        "max_score":
            max(scores)
            if scores
            else None,

        "avg_score":
            (
                sum(scores)
                / len(scores)
            )
            if scores
            else None,
    }

    passed = (
        len(issues) == 0
    )

    return {
        "passed":
            passed,

        "ready_for_llm":
            passed,

        "issues":
            issues,

        "metrics":
            metrics,
    }
