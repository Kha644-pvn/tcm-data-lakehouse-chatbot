"""Smoke test of experimental hybrid_service; does not modify the API."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from rag.hybrid_service import hybrid_search


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="rag/eval_cases_full_yhct.json")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--candidate-k", type=int, default=50)
    parser.add_argument("--output", default="rag/hybrid_service_smoke_report.json")
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8-sig"))
    details = []
    for case in cases:
        hits = hybrid_search(case["query"], top_k=args.top_k,
                             candidate_k=args.candidate_k)
        correct = None
        for item in hits:
            if (item.get("document_id") in case["expected_document_ids"]
                    and item.get("page_or_section") == case["expected_page"]):
                correct = item["rank"]
                break
        details.append({"id": case["id"], "rank": correct,
                        "top": [{"document_id": item.get("document_id"),
                                 "page_or_section": item.get("page_or_section"),
                                 "chunk_id": item.get("chunk_id"),
                                 "score_kind": item["score_kind"]} for item in hits]})
        print(f'{case["id"]}: rank={correct or "-"}')

    total = len(details)
    hits = sum(item["rank"] is not None for item in details)
    mrr = sum(1 / item["rank"] for item in details if item["rank"]) / total if total else 0.0
    report = {"method": "hybrid_bm25_2_unique_page_v1",
              "cases": total, "hit_at_k": hits / total if total else 0.0,
              "mrr": mrr, "top_k": args.top_k, "details": details}
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f'HYBRID SERVICE SMOKE: COMPLETE | {hits}/{total} | MRR={mrr:.4f}')
    print(f'Report: {out}')


if __name__ == "__main__":
    main()
