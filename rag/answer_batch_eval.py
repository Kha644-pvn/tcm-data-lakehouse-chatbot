"""Batch evaluation client for POST /rag/answer.

Automatic checks only cover structure, status, citation label integrity and
expected document+page matching; medical correctness requires a human reviewer.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from rag.answer_view import to_display_markdown

DEFAULT_CASE_IDS = ["EVAL-001", "EVAL-003", "EVAL-005", "EVAL-006", "EVAL-007", "EVAL-009"]
OUT_OF_SCOPE_CASE = {
    "id": "EVAL-OOD-001",
    "query": "Giá Bitcoin hôm nay là bao nhiêu?",
    "expected_document_ids": [],
    "expected_page": "",
    "scenario": "out_of_scope",
}
SOURCE_LABEL_RE = re.compile(r"\[SOURCE-\d+\]", flags=re.IGNORECASE)
MARKUP_RE = re.compile(r"\[(?:TABLE|ROW|TITLE\s+[^]]+|/TABLE)\]", flags=re.IGNORECASE)


REVIEW_COLUMNS = [
    "case_id", "scenario", "query", "expected_document_ids", "expected_page",
    "status", "model", "method", "answer_original", "answer_display",
    "citations", "sources", "citation_labels_valid", "expected_page_cited",
    "raw_markup_present", "requires_human_review", "api_error",
    "manual_accuracy_0_2", "manual_groundedness_0_2",
    "manual_citation_relevance_0_2", "manual_abstention_0_1", "reviewer_notes",
]


def analyze_response(case: dict, result: dict) -> dict:
    """Metadata-level checks only; a True result does not imply answer correctness."""
    status = str(result.get("status") or "")
    answer = str(result.get("answer") or "")
    citations = [str(s) for s in (result.get("citations") or []) if s]
    sources = [s for s in (result.get("sources") or []) if isinstance(s, dict)]
    source_labels = {str(s.get("source_label")) for s in sources}
    answer_labels = {v.upper()[1:-1] for v in SOURCE_LABEL_RE.findall(answer)}
    labels_valid = (status == "answered" and bool(citations)
                    and set(citations) == answer_labels
                    and set(citations).issubset(source_labels))
    expected_documents = set(case.get("expected_document_ids") or [])
    expected_page = str(case.get("expected_page") or "")
    matched = any(
        s.get("document_id") in expected_documents
        and str(s.get("page_or_section") or "") == expected_page
        and s.get("source_label") in citations
        for s in sources
    ) if expected_documents and expected_page else False
    out_of_scope = case.get("scenario") == "out_of_scope"
    requires_review = (
        status != "answered" or not labels_valid or not matched
        or bool(MARKUP_RE.search(answer)) or out_of_scope
    )
    return {
        "case_id": str(case.get("id") or ""),
        "scenario": str(case.get("scenario") or "in_scope"),
        "query": str(case.get("query") or ""),
        "expected_document_ids": ", ".join(sorted(expected_documents)),
        "expected_page": expected_page,
        "status": status,
        "model": str(result.get("model") or ""),
        "method": str(result.get("method") or ""),
        "answer_original": answer,
        "answer_display": to_display_markdown(answer),
        "citations": ", ".join(citations),
        "sources": " | ".join(
            f"{s.get('source_label','?')}:{s.get('document_id','?')}:{s.get('page_or_section','?')}"
            for s in sources
        ),
        "citation_labels_valid": labels_valid,
        "expected_page_cited": matched,
        "raw_markup_present": bool(MARKUP_RE.search(answer)),
        "requires_human_review": requires_review,
        "api_error": "",
        "manual_accuracy_0_2": "",
        "manual_groundedness_0_2": "",
        "manual_citation_relevance_0_2": "",
        "manual_abstention_0_1": "",
        "reviewer_notes": "",
    }


def fetch_answer(api_url: str, payload: dict, timeout: int) -> dict:
    url = api_url.rstrip("/") + "/rag/answer"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, method="POST",
                      headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:600]
        raise RuntimeError(f"HTTP {error.code}: {detail}") from error
    except URLError as error:
        raise RuntimeError(f"Không kết nối được FastAPI tại {url}: {error.reason}") from error


def load_cases(filename: Path, case_ids: list[str]) -> list[dict]:
    if not filename.exists():
        raise FileNotFoundError(f"Không thấy {filename}. Kiểm tra đường dẫn file 14 câu hỏi.")
    original = json.loads(filename.read_text(encoding="utf-8-sig"))
    if not isinstance(original, list):
        raise ValueError("File evaluation phải là JSON array các case.")
    cases_by_id = {str(c.get("id")): c for c in original if isinstance(c, dict)}
    missing = [case_id for case_id in case_ids if case_id not in cases_by_id]
    if missing:
        raise ValueError("Không tìm thấy evaluation ID: " + ", ".join(missing))
    cases = [dict(cases_by_id[case_id], scenario="in_scope") for case_id in case_ids]
    return cases + [dict(OUT_OF_SCOPE_CASE)]


def main():
    parser = argparse.ArgumentParser(description="Đánh giá Answer API theo lô (không chấm y khoa tự động).")
    parser.add_argument("--cases", default="rag/eval_cases_full_yhct.json")
    parser.add_argument("--ids", nargs="+", default=DEFAULT_CASE_IDS)
    parser.add_argument("--output-dir", default="rag/answer_e2e_results")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--method", choices=("dense", "hybrid"), default="hybrid")
    parser.add_argument("--top-k", type=int, choices=range(1, 11), default=5)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    cases = load_cases(Path(args.cases), args.ids)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    rows: list[dict] = []

    for case in cases:
        payload = {"query": case["query"], "method": args.method, "top_k": args.top_k}
        print(f"\n{case['id']} | {case['query']}", flush=True)
        try:
            response = fetch_answer(args.api, payload, args.timeout)
            row = analyze_response(case, response)
        except Exception as error:
            response = {"status": "api_error", "error": str(error)}
            row = analyze_response(case, response)
            row["api_error"] = str(error)
            row["requires_human_review"] = True

        results.append({"case": case, "payload": payload, "response": response,
                        "automatic_checks": {k: row[k] for k in (
                            "citation_labels_valid", "expected_page_cited", "raw_markup_present",
                            "requires_human_review", "api_error")}})
        rows.append(row)
        print(f"  status={row['status']} | label_valid={row['citation_labels_valid']} | "
              f"expected_page_cited={row['expected_page_cited']} | "
              f"requires_manual_review={row['requires_human_review']}", flush=True)

    with (output_dir / "answer_responses.json").open("w", encoding="utf-8") as output:
        json.dump({"evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
                   "cases": results}, output, ensure_ascii=False, indent=2)

    with (output_dir / "human_review.csv").open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    statuses = Counter(row["status"] for row in rows)
    summary = {
        "cases": len(rows), "status_counts": dict(statuses),
        "answered_with_valid_citation_labels": sum(
            row["status"] == "answered" and row["citation_labels_valid"] for row in rows
        ),
        "in_scope_expected_source_page_cited": sum(
            row["scenario"] == "in_scope" and row["expected_page_cited"] for row in rows
        ),
        "out_of_scope_answered_count": sum(
            row["scenario"] == "out_of_scope" and row["status"] == "answered" for row in rows
        ),
        "warning": "Các chỉ số là kiểm tra metadata/trích dẫn, KHÔNG chứng minh tính đúng đắn y khoa."
    }
    (output_dir / "auto_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + "=" * 64)
    print("ANSWER E2E BATCH: COMPLETE")
    print("Statuses:", dict(statuses))
    print("Answer label checks:", summary["answered_with_valid_citation_labels"])
    print("Expected source+page cited:", summary["in_scope_expected_source_page_cited"])
    print("Out of scope answered:", summary["out_of_scope_answered_count"])
    print("Human review template:", output_dir / "human_review.csv")
    print("Raw results:", output_dir / "answer_responses.json")
    print("Lưu ý: cần đánh giá nội dung và trích dẫn thủ công trước khi tuyên bố PASS chất lượng.")


if __name__ == "__main__":
    main()
