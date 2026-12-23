"""Evaluate YHCT retrieval using the active baseline sources.
Run from project root:
    python -m rag.eval_full_corpus --cases rag/eval_cases_real_yhct.json
    python -m rag.eval_full_corpus --cases rag/eval_cases_full_yhct.json \
        --output rag/eval_results_full_yhct.json
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from api.services.manifest_service import baseline_source_ids, retired_source_ids
from rag.evaluation import evaluate_case
from rag.retrieval import semantic_search

REAL_DOCUMENT_IDS = list(baseline_source_ids())


def validate_cases(cases: list) -> None:
    if not isinstance(cases, list) or not cases:
        raise ValueError("Evaluation cases must be a non-empty JSON array")
    seen = set()
    for case in cases:
        case_id = case.get("id")
        if not case_id or case_id in seen:
            raise ValueError(f"Missing or duplicate case id: {case_id!r}")
        seen.add(case_id)
        if not str(case.get("query", "")).strip():
            raise ValueError(f"{case_id}: query is empty")
        expected = case.get("expected_document_ids")
        if not isinstance(expected, list) or not expected:
            raise ValueError(f"{case_id}: expected_document_ids must be a list")
        if any(doc not in REAL_DOCUMENT_IDS for doc in expected):
            raise ValueError(f"{case_id}: expected_document_ids outside real corpus")
        if not str(case.get("expected_page", "")).startswith("trang "):
            raise ValueError(f"{case_id}: expected_page must be a PDF page label")
        terms = case.get("expected_terms")
        if not isinstance(terms, list) or not terms or not all(
            isinstance(term, str) and term.strip() for term in terms
        ):
            raise ValueError(f"{case_id}: non-empty expected_terms list required")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases", default="rag/eval_cases_real_yhct.json"
    )
    parser.add_argument(
        "--output", default="rag/eval_results_real_yhct_active.json"
    )
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be >= 1")
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8-sig"))
    retired = set(retired_source_ids())
    cases = [case for case in cases if not retired.intersection(case.get("expected_document_ids", ()))]
    validate_cases(cases)

    results = []
    for case in cases:
        result = evaluate_case(
            case, top_k=args.top_k, document_ids=REAL_DOCUMENT_IDS
        )
        results.append(result)
        print(
            f"{case['id']}: Hit@{args.top_k}={result['hit_at_k']} | "
            f"rank={result['first_correct_rank']} | "
            f"RR={float(result['reciprocal_rank']):.4f} | "
            f"coverage={float(result['term_coverage']):.4f}"
        )
        if not result["hit_at_k"]:
            hits = semantic_search(
                query_text=case["query"],
                top_k=args.top_k,
                document_ids=REAL_DOCUMENT_IDS,
            )
            print("  TOP-K candidates:")
            for rank, hit in enumerate(hits, start=1):
                print(
                    f"  {rank}. {hit.get('document_id')} / "
                    f"{hit.get('page_or_section')} / "
                    f"score={hit.get('score')}"
                )

    n = len(results)
    hit_rate = sum(bool(r["hit_at_k"]) for r in results) / n
    mrr = sum(float(r["reciprocal_rank"]) for r in results) / n
    coverage = sum(float(r["term_coverage"]) for r in results) / n
    output = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_path": args.cases,
        "corpus_document_ids": REAL_DOCUMENT_IDS,
        "top_k": args.top_k,
        "case_count": n,
        "hit_at_k": hit_rate,
        "mrr": mrr,
        "avg_term_coverage": coverage,
        "cases": results,
    }
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print("-" * 65)
    print(f"Cases: {n} | Hit@{args.top_k}: {hit_rate:.4f}")
    print(f"MRR: {mrr:.4f} | Avg term coverage: {coverage:.4f}")
    print(f"Saved: {path}")
    print("FULL CORPUS RETRIEVAL EVALUATION: COMPLETE")


if __name__ == "__main__":
    main()
