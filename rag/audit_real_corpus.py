"""Audit active baseline YHCT sources through API handoff and Qdrant lineage.
Run from project root: python -m rag.audit_real_corpus
This is read-only for PostgreSQL, Delta, API and Qdrant; writes a JSON report.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from qdrant_client.models import FieldCondition, Filter, MatchValue

from api.services.manifest_service import baseline_source_ids, retired_source_ids
from rag.clients.qdrant_client import get_qdrant_client
from rag.config import QDRANT_COLLECTION_NAME

API_BASE = "http://127.0.0.1:8000"
VERSION = "v1.0"
EXPECTED_SILVER = {
    "SRC-03": 88,
    "SRC-05": 481,
    "SRC-06": 340,
    "SRC-07": 119,
    "SRC-08": 184,
    "SRC-09": 166,
}
REPORT = Path("rag/active_corpus_audit_report.json")


def get_json(url: str) -> dict:
    with urlopen(url, timeout=120) as response:
        return json.load(response)


def main() -> None:
    handoff = get_json(f"{API_BASE}/handoff/rag-ready")
    ready = {
        (entry["document_id"], entry["version"]): entry
        for entry in handoff.get("documents", [])
    }
    if set(retired_source_ids()).intersection(document for document, _ in ready):
        raise RuntimeError("Handoff trả về nguồn đã rút khỏi tập tài liệu.")
    qdrant = get_qdrant_client()
    docs = []
    all_points = 0

    for document_id in baseline_source_ids():
        expected_count = EXPECTED_SILVER[document_id]
        handoff_row = ready.get((document_id, VERSION))
        if handoff_row is None:
            raise RuntimeError(f"{document_id}: missing from RAG handoff")
        if int(handoff_row["silver_passage_count"]) != expected_count:
            raise RuntimeError(f"{document_id}: handoff passage count mismatch")

        uri = (
            f"{API_BASE}/sources/{quote(document_id)}/silver-passages"
            f"?version={quote(VERSION)}"
        )
        api_data = get_json(uri)
        passages = api_data.get("passages", [])
        if len(passages) != expected_count:
            raise RuntimeError(
                f"{document_id}: API returned {len(passages)}, expected {expected_count}"
            )
        by_id = {str(p["passage_id"]).lower(): p for p in passages}
        if len(by_id) != expected_count:
            raise RuntimeError(f"{document_id}: duplicate passage_id in API")

        condition = Filter(must=[
            FieldCondition(
                key="document_id", match=MatchValue(value=document_id)
            ),
            FieldCondition(
                key="version", match=MatchValue(value=VERSION)
            ),
        ])
        count = qdrant.count(
            collection_name=QDRANT_COLLECTION_NAME,
            count_filter=condition,
            exact=True,
        ).count
        if count <= 0:
            raise RuntimeError(f"{document_id}: Qdrant has no points")

        points, _ = qdrant.scroll(
            collection_name=QDRANT_COLLECTION_NAME,
            scroll_filter=condition,
            limit=5,
            with_payload=True,
            with_vectors=False,
        )
        if not points:
            raise RuntimeError(f"{document_id}: failed Qdrant sampling")
        for point in points:
            payload = point.payload or {}
            pid = str(payload.get("passage_id", "")).lower()
            source = by_id.get(pid)
            if source is None:
                raise RuntimeError(
                    f"{document_id}: Qdrant passage_id {pid!r} not found in API"
                )
            for field in ("document_id", "manifest_id", "page_or_section"):
                if str(payload.get(field, "")) != str(source[field]):
                    raise RuntimeError(
                        f"{document_id}: payload mismatch for {field} / {pid}"
                    )
            if str(payload.get("version", "")) != VERSION:
                raise RuntimeError(f"{document_id}: vector version mismatch")

        all_points += count
        docs.append({
            "document_id": document_id,
            "version": VERSION,
            "silver_passages": expected_count,
            "qdrant_points": count,
            "lineage_samples_checked": len(points),
            "status": "PASS",
        })
        print(
            f"{document_id}: Silver={expected_count} "
            f"Qdrant={count} lineage={len(points)}/5 PASS"
        )

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "collection": QDRANT_COLLECTION_NAME,
        "document_count": len(docs),
        "silver_passages": sum(item["silver_passages"] for item in docs),
        "qdrant_points": all_points,
        "documents": docs,
        "scope": "Internal technical lineage check; not OCR/medical validation",
    }
    REPORT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("-" * 65)
    print(f"TOTAL: {len(docs)} docs | {report['silver_passages']} passages | {all_points} Qdrant points")
    print(f"REPORT: {REPORT}")
    print("REAL CORPUS AUDIT: PASS")


if __name__ == "__main__":
    main()
