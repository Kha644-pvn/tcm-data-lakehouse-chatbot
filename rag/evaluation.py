import json
from pathlib import Path

from rag.retrieval import semantic_search


EVAL_FILE = (
    Path(__file__).parent
    / "eval_cases.json"
)


def load_eval_cases():
    with open(
        EVAL_FILE,
        "r",
        encoding="utf-8",
    ) as f:
        return json.load(f)


def normalize_text(value):
    return str(
        value or ""
    ).strip().lower()


def evaluate_case(
    case: dict,
    top_k: int = 5,
    document_ids=None,

):
    results = semantic_search(
        query_text=case["query"],
        top_k=top_k,
        document_ids=document_ids,

    )

    expected_documents = {
        normalize_text(x)
        for x in case[
            "expected_document_ids"
        ]
    }

    expected_page = normalize_text(
        case.get(
            "expected_page"
        )
    )

    # ==========================================
    # Find first correct retrieval
    # ==========================================

    first_correct_rank = None

    for result in results:

        document_id = normalize_text(
            result.get(
                "document_id"
            )
        )

        page = normalize_text(
            result.get(
                "page_or_section"
            )
        )

        document_match = (
            document_id
            in expected_documents
        )

        page_match = (
            not expected_page
            or page == expected_page
        )

        if (
            document_match
            and page_match
        ):
            first_correct_rank = (
                result["rank"]
            )
            break

    hit = (
        first_correct_rank
        is not None
    )

    reciprocal_rank = (
        1.0 / first_correct_rank
        if first_correct_rank
        else 0.0
    )

    # ==========================================
    # Keyword coverage
    # ==========================================

    retrieved_text = " ".join(
        normalize_text(
            result.get(
                "chunk_text"
            )
        )
        for result in results
    )

    expected_terms = (
        case.get(
            "expected_terms",
            [],
        )
    )

    matched_terms = [
        term
        for term in expected_terms
        if normalize_text(term)
        in retrieved_text
    ]

    term_coverage = (
        len(matched_terms)
        / len(expected_terms)
        if expected_terms
        else 1.0
    )

    return {
        "id":
            case["id"],

        "query":
            case["query"],

        "hit_at_k":
            hit,

        "first_correct_rank":
            first_correct_rank,

        "reciprocal_rank":
            reciprocal_rank,

        "matched_terms":
            matched_terms,

        "expected_terms":
            expected_terms,

        "term_coverage":
            term_coverage,

        "retrieved_count":
            len(results),
    }


def run_evaluation(
    top_k: int = 5,
):
    cases = load_eval_cases()

    results = []

    for case in cases:

        result = evaluate_case(
            case,
            top_k=top_k,
        )

        results.append(
            result
        )

    total = len(results)

    hit_rate = (
        sum(
            1
            for item in results
            if item["hit_at_k"]
        )
        / total
        if total
        else 0.0
    )

    mrr = (
        sum(
            item[
                "reciprocal_rank"
            ]
            for item in results
        )
        / total
        if total
        else 0.0
    )

    avg_term_coverage = (
        sum(
            item[
                "term_coverage"
            ]
            for item in results
        )
        / total
        if total
        else 0.0
    )

    return {
        "top_k":
            top_k,

        "case_count":
            total,

        "hit_rate":
            hit_rate,

        "mrr":
            mrr,

        "avg_term_coverage":
            avg_term_coverage,

        "cases":
            results,
    }