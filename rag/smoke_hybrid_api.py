"""Smoke-test FastAPI /rag/search and /rag/context for Dense and Hybrid.

Run (FastAPI must be up):
  python -m rag.smoke_hybrid_api
  python -m rag.smoke_hybrid_api --url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


QUERY = "Ỉa chảy cấp tính có mấy loại?"


def post_json(base_url: str, path: str, payload: dict):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        base_url.rstrip("/") + path,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
            return response.status, body
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
        except json.JSONDecodeError:
            detail = raw
        return exc.code, detail


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()

    for method in ("dense", "hybrid"):
        payload = {
            "query": QUERY,
            "top_k": 5,
            "method": method,
            "document_ids": ["SRC-05", "SRC-06"],
        }
        status, search = post_json(args.url, "/rag/search", payload)
        assert status == 200, f"{method} /search: HTTP {status} {search}"
        assert search.get("method") == method
        assert search.get("result_count", 0) > 0
        assert search["result_count"] == len(search["results"])
        expected_type = "rrf" if method == "hybrid" else "cosine_similarity"
        for item in search["results"]:
            assert item.get("document_id") in {"SRC-05", "SRC-06"}
            assert item.get("score_type") == expected_type
            for field in ("chunk_id", "passage_id", "manifest_id", "page_or_section", "chunk_text"):
                assert item.get(field), f"{method} missing {field}"
        print(f"{method.upper():6} /rag/search  PASS | hits={search['result_count']}")

        status, context = post_json(args.url, "/rag/context", payload)
        assert status == 200, f"{method} /context: HTTP {status} {context}"
        assert context.get("retrieval_method") == method
        assert context.get("result_count", 0) > 0
        assert context["quality"]["passed"] is True, context["quality"]
        assert context["quality"]["metrics"].get("score_type") == expected_type
        assert "[SOURCE-1]" in context["context"]
        print(f"{method.upper():6} /rag/context PASS | quality=PASS | score_type={expected_type}")

    # Confirm metadata filters apply to both retrieval routes; no unrelated documents.
    for path in ("/rag/search", "/rag/context"):
        status, result = post_json(args.url, path, {
            "query": QUERY, "method": "hybrid", "top_k": 5,
            "document_id": "SRC-05", "version": "v1.0",
        })
        assert status == 200, f"filter {path}: HTTP {status} {result}"
        sources = result["results"] if path.endswith("search") else result["sources"]
        assert sources, f"filter {path}: no results"
        assert all(x.get("document_id") == "SRC-05" and x.get("version") == "v1.0" for x in sources)
        print(f"HYBRID {path} metadata filter PASS")

    status, _ = post_json(args.url, "/rag/search", {
        "query": QUERY, "method": "hybrid", "document_id": "SRC-10",
    })
    assert status == 400, f"Expected HTTP 400 for unsupported hybrid source, got {status}"
    print("HYBRID unsupported SRC-10  PASS | HTTP 400")
    print("HYBRID API INTEGRATION: PASS")


if __name__ == "__main__":
    main()
