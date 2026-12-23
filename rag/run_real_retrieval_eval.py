
import json
from pathlib import Path

from rag.evaluation import evaluate_case
from rag.retrieval import semantic_search


BASE_DIR = Path(__file__).parent

EVAL_FILE = BASE_DIR / "eval_cases_real_yhct.json"
OUTPUT_FILE = BASE_DIR / "eval_results_real_yhct.json"

TOP_K = 5
REAL_DOCUMENT_IDS = [
    "SRC-05",
    "SRC-06",
]


def main():

    with open(EVAL_FILE, "r", encoding="utf-8") as f:
        cases = json.load(f)

    results = []

    print("=" * 70)
    print("REAL YHCT RETRIEVAL EVALUATION")
    print("=" * 70)

    for case in cases:

        result = evaluate_case(
            case,
            top_k=TOP_K,
            document_ids=REAL_DOCUMENT_IDS,
        )

        results.append(result)

        print()
        print("-" * 70)
        print(case["id"], "-", case["query"])

        print("Expected documents:", case["expected_document_ids"])
        print("Expected page:", case["expected_page"])

        print("Hit@5:", result["hit_at_k"])
        print("First correct rank:", result["first_correct_rank"])
        print("RR:", round(result["reciprocal_rank"], 4))
        print("Term coverage:", round(result["term_coverage"], 4))
        print("Matched terms:", result["matched_terms"])

        # Nếu không tìm đúng nguồn/trang,
        # in kết quả Top-5 để chẩn đoán.
        if not result["hit_at_k"]:

            print()
            print("TOP-5 RETRIEVAL DIAGNOSTICS")

            retrieved = semantic_search(
                query_text=case["query"],
                top_k=TOP_K,
                document_ids=REAL_DOCUMENT_IDS,
            )

            for item in retrieved:

                print(
                    f"Rank {item['rank']} | "
                    f"score={item['score']:.4f} | "
                    f"document={item['document_id']} | "
                    f"page={item['page_or_section']}"
                )

                print(
                    str(item["chunk_text"])[:180]
                )

                print("-" * 40)

    total = len(results)

    hit_rate = (
        sum(r["hit_at_k"] for r in results) / total
        if total else 0.0
    )

    mrr = (
        sum(r["reciprocal_rank"] for r in results) / total
        if total else 0.0
    )

    avg_coverage = (
        sum(r["term_coverage"] for r in results) / total
        if total else 0.0
    )

    report = {
        "dataset": "real_yhct",
        "top_k": TOP_K,
        "case_count": total,
        "hit_at_5": hit_rate,
        "mrr": mrr,
        "avg_term_coverage": avg_coverage,
        "cases": results,
    }

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            report,
            f,
            ensure_ascii=False,
            indent=2,
        )

    print()
    print("=" * 70)
    print("REAL YHCT RETRIEVAL BASELINE")
    print("=" * 70)

    print("Cases:", total)
    print("Hit@5:", round(hit_rate, 4))
    print("MRR:", round(mrr, 4))
    print("Avg term coverage:", round(avg_coverage, 4))
    print("Saved:", OUTPUT_FILE)

    print()
    print("REAL RETRIEVAL EVALUATION: COMPLETE")


if __name__ == "__main__":
    main()
