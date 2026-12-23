"""Inspect one live Ollama answer locally, without changing any DB/vector data."""
from __future__ import annotations

import argparse

from rag.answer_service import validate_and_normalize_citations
from rag.context_builder import build_context
from rag.context_quality import validate_context_package
from rag.ollama_client import chat_with_evidence


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--query", default="Ỉa chảy cấp tính có mấy loại theo tài liệu YHCT?"
    )
    parser.add_argument("--method", choices=("dense", "hybrid"), default="hybrid")
    args = parser.parse_args()

    pkg = build_context(
        query_text=args.query,
        method=args.method,
        top_k=5,
        document_ids=["SRC-05", "SRC-06"],
    )
    quality = validate_context_package(pkg)
    labels = {s["source_label"] for s in pkg.get("sources", [])}
    print("quality:", quality)
    print("result_count:", pkg.get("result_count"))
    print("available_source_labels:", sorted(labels))
    if not quality["ready_for_llm"]:
        print("Not ready for LLM; no call made")
        return

    raw, model = chat_with_evidence(args.query, pkg["context"])
    normalized, valid, invalid = validate_and_normalize_citations(raw, labels)
    print("model:", model)
    print("raw_model_answer:\n", raw)
    print("recognized_labels:", valid)
    print("invalid_labels:", invalid)
    print("normalized_answer:\n", normalized)


if __name__ == "__main__":
    main()
