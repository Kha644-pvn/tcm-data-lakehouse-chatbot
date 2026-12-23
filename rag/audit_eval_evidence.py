"""Check whether each labeled document/page has indexed text in Qdrant.
Read-only; does not verify medical correctness or PDF printed page numbers.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

from qdrant_client.models import FieldCondition, Filter, MatchValue
from rag.clients.qdrant_client import get_qdrant_client
from rag.config import QDRANT_COLLECTION_NAME


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="rag/eval_cases_full_yhct.json")
    parser.add_argument("--only", nargs="*", default=None,
                        help="e.g. EVAL-002 EVAL-004 EVAL-006 EVAL-007")
    args = parser.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8-sig"))
    if args.only:
        wanted = set(args.only)
        cases = [case for case in cases if case["id"] in wanted]
    client = get_qdrant_client()
    any_missing = False
    for case in cases:
        print("\n" + "=" * 72)
        print(f"{case['id']} | {case['query']}")
        for doc_id in case["expected_document_ids"]:
            flt = Filter(must=[
                FieldCondition(key="document_id", match=MatchValue(value=doc_id)),
                FieldCondition(key="page_or_section", match=MatchValue(value=case["expected_page"])),
            ])
            count = client.count(collection_name=QDRANT_COLLECTION_NAME,
                                 count_filter=flt, exact=True).count
            status = "PRESENT" if count else "MISSING"
            print(f"  {doc_id} / {case['expected_page']}: {count} chunks [{status}]")
            if not count:
                any_missing = True
                continue
            hits, _ = client.scroll(collection_name=QDRANT_COLLECTION_NAME,
                                    scroll_filter=flt, limit=2,
                                    with_payload=True, with_vectors=False)
            for hit in hits:
                p = hit.payload or {}
                snippet = str(p.get("chunk_text") or "").replace("\n", " ")
                print("    ", snippet[:260])
    print("\nEVIDENCE INDEX AUDIT:", "MISSING PAGES FOUND" if any_missing else "ALL PAGES PRESENT")
    if any_missing:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
