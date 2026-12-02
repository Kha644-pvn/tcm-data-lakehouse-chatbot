"""Index migrated real legacy YHCT sources using existing single-doc RAG code.

Copy to rag/index_legacy_batch.py and run from repository root:
  python -m rag.index_legacy_batch
  python -m rag.index_legacy_batch --documents SRC-03 SRC-07

Qdrant point IDs are already deterministic in rag.indexing.index_single_document.
Re-running is permitted, but will recompute embeddings.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from qdrant_client.models import FieldCondition, Filter, MatchValue

from api.services.manifest_service import baseline_source_ids
from rag.clients.qdrant_client import get_qdrant_client
from rag.config import QDRANT_COLLECTION_NAME
from rag.indexing import index_single_document


TARGETS = baseline_source_ids()
VERSION = "v1.0"
HANDOFF_URL = "http://127.0.0.1:8000/handoff/rag-ready"
REPORT_PATH = Path("rag/legacy_batch_index_report.json")


def get_ready_docs() -> dict[tuple[str, str], dict]:
    with urlopen(HANDOFF_URL, timeout=45) as response:
        data = json.load(response)
    return {
        (item["document_id"], item["version"]): item
        for item in data.get("documents", [])
    }


def qdrant_count(client, document_id: str) -> int:
    result = client.count(
        collection_name=QDRANT_COLLECTION_NAME,
        count_filter=Filter(must=[
            FieldCondition(
                key="document_id", match=MatchValue(value=document_id)
            ),
            FieldCondition(
                key="version", match=MatchValue(value=VERSION)
            ),
        ]),
        exact=True,
    )
    return result.count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--documents", nargs="+", choices=TARGETS, default=list(TARGETS),
        help="Subset to index; default: all active baseline sources",
    )
    args = parser.parse_args()
    sources = list(dict.fromkeys(args.documents))
    ready_docs = get_ready_docs()
    for doc in sources:
        key = (doc, VERSION)
        if key not in ready_docs:
            raise RuntimeError(
                f"{doc}: not in /handoff/rag-ready (v1.0); "
                "complete metadata migration and restart/check API first"
            )
        count = ready_docs[key].get("silver_passage_count")
        print(f"{doc}: handoff PASS; Silver passages={count}")
        if count is not None and int(count) < 1:
            raise RuntimeError(f"{doc}: API reports zero Silver passages")

    client = get_qdrant_client()
    report = {
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "version": VERSION,
        "collection": QDRANT_COLLECTION_NAME,
        "results": [],
    }
    for doc in sources:
        print("\n" + "=" * 65, flush=True)
        print(f"INDEXING {doc} / {VERSION}", flush=True)
        result = index_single_document(document_id=doc, version=VERSION)
        points = qdrant_count(client, doc)
        if points <= 0:
            raise RuntimeError(f"{doc}: zero points after indexing")
        report["results"].append({
            "document_id": doc,
            "qdrant_points": points,
            "index_result": result,
        })
        REPORT_PATH.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        print(f"{doc}: Qdrant points={points} -- PASS", flush=True)

    print("\nLEGACY BATCH INDEXING: PASS")
    print("Report:", REPORT_PATH)
    print("Total points in selected docs:", sum(
        item["qdrant_points"] for item in report["results"]
    ))


if __name__ == "__main__":
    main()
