from rag.evaluation import (
    run_evaluation,
)


def main():

    print("=" * 70)
    print("RAG RETRIEVAL BASELINE EVALUATION")
    print("=" * 70)

    result = run_evaluation(
        top_k=5
    )

    print()
    print(
        "Cases:",
        result["case_count"],
    )

    print(
        "Hit@5:",
        round(
            result["hit_rate"],
            4,
        ),
    )

    print(
        "MRR:",
        round(
            result["mrr"],
            4,
        ),
    )

    print(
        "Avg term coverage:",
        round(
            result[
                "avg_term_coverage"
            ],
            4,
        ),
    )

    print()
    print("=" * 70)
    print("PER CASE")
    print("=" * 70)

    for case in result[
        "cases"
    ]:

        print()
        print(
            case["id"],
            "-",
            case["query"],
        )

        print(
            "Hit@5:",
            case["hit_at_k"],
        )

        print(
            "First correct rank:",
            case[
                "first_correct_rank"
            ],
        )

        print(
            "RR:",
            round(
                case[
                    "reciprocal_rank"
                ],
                4,
            ),
        )

        print(
            "Term coverage:",
            round(
                case[
                    "term_coverage"
                ],
                4,
            ),
        )

        print(
            "Matched:",
            case[
                "matched_terms"
            ],
        )

    print()
    print("=" * 70)
    print(
        "RETRIEVAL BASELINE: COMPLETE"
    )
    print("=" * 70)


if __name__ == "__main__":
    main()