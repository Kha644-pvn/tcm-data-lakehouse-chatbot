"""Live check for one manually verified YHCT answer and its supporting citation.

This is a case-specific smoke test, NOT a general medical correctness checker.
Requires FastAPI /rag/answer and Ollama running locally.
"""
from __future__ import annotations

import json
import re
from urllib.request import Request, urlopen

from rag.answer_quality import classify_answer_consistency, normalized_plain

API = "http://127.0.0.1:8000/rag/answer"
QUERY = "Ỉa chảy cấp tính có mấy loại theo tài liệu YHCT?"


def _two_verified_categories(answer: str) -> bool:
    """Verify two known labels AND their two-category structure in one fixture.

    This is intentionally NOT a generic medical/entailment validator.
    It accepts prose, numbered items, two bullet items, or exactly two
    [ROW] blocks; it rejects unsupported extra rows or single-category text.
    """
    norm = normalized_plain(answer)
    labels = ("han thap", "thap nhiet")
    if not all(re.search(r"\b" + label + r"\b", norm) for label in labels):
        return False

    # In a table or explicit itemized list, the number of *items* states
    # the cardinality even if the word 'two' never appears.
    rows = re.findall(
        r"\[ROW\]\s*(.*?)(?=\[ROW\]|\[/TABLE\]|$)",
        answer,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if rows:
        if len(rows) != 2:
            return False
        row_types = []
        for row in rows:
            plain = normalized_plain(row)
            present = [label for label in labels if re.search(r"\b" + label + r"\b", plain)]
            if len(present) != 1:
                return False
            row_types.append(present[0])
        return set(row_types) == set(labels)

    # If there is a table block but it is malformed, don't use a textual
    # fallback to accept an ambiguous or broken table.
    if re.search(r"\[(?:TABLE|/TABLE)\]", answer, flags=re.IGNORECASE):
        return False

    bullet_lines = re.findall(
        r"^\s*[-*•]\s+(.+?)\s*$", answer, flags=re.MULTILINE
    )
    if bullet_lines:
        if len(bullet_lines) != 2:
            return False
        row_types = []
        for line in bullet_lines:
            plain = normalized_plain(line)
            present = [label for label in labels if re.search(r"\b" + label + r"\b", plain)]
            if len(present) != 1:
                return False
            row_types.append(present[0])
        return set(row_types) == set(labels)

    # Explicit cardinality or a two-item numbered enumeration.
    if re.search(r"\b(?:2|hai)\s+(?:loai|the|nhom)\b", norm):
        return True
    numbered = (
        r"\b1\s+(?:do\s+)?han\s+thap\b.*\b2\s+(?:do\s+)?thap\s+nhiet\b",
        r"\b1\s+(?:do\s+)?thap\s+nhiet\b.*\b2\s+(?:do\s+)?han\s+thap\b",
    )
    return any(re.search(pattern, norm) for pattern in numbered)


def check_known_answer(response: dict) -> None:
    """Assert that the retrieved evidence supports this ONE verified fixture.

    Accept equivalent descriptions '2 loại', '2 thể', 'hai loại', etc.,
    provided both 'hàn thấp' and 'thấp nhiệt' are actually present.
    """
    answer = str(response.get("answer") or "")
    labels = response.get("citations") or []
    sources = response.get("sources") or []

    assert response.get("status") == "answered", (
        f"Known-evidence question not answered: {response.get('status')}"
    )
    assert labels, "Answer has no citations"
    assert classify_answer_consistency(answer, labels) == "normal", (
        "Answer includes a contradictory evidence-refusal"
    )

    assert _two_verified_categories(answer), (
        "Answer must contain exactly the 2 supported categories "
        "(han thap / thap nhiet), expressed as prose, two numbered items, "
        "two bullet items, or two [ROW] blocks"
    )

    assert sources, "Answered but sources list is empty"
    source_labels = {str(s.get("source_label")) for s in sources}
    assert set(labels) == source_labels, "Citations and sources do not match"

    # This fixture was MANUALLY checked against the PDF.
    # Page 175 discusses medicinal plants, not this classification.
    for source in sources:
        assert (
            source.get("document_id") == "SRC-05"
            and source.get("page_or_section") == "trang 453"
        ), ("Unsupported citation for this specific question: "
            f"{source.get('document_id')} / {source.get('page_or_section')}")


def call(top_k: int) -> dict:
    payload = {
        "query": QUERY,
        "method": "hybrid",
        "top_k": top_k,
        "document_ids": ["SRC-05", "SRC-06"],
    }
    req = Request(
        API,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )
    with urlopen(req, timeout=240) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    for top_k in (1, 5):
        print("=" * 65)
        print(f"HYBRID TOP-{top_k}")
        response = call(top_k)
        print("Status:", response.get("status"))
        print("Answer:", response.get("answer"))
        print("Citations:", response.get("citations"))
        print("Validation:", response.get("citation_validation"))
        for source in response.get("sources", []):
            print("Source:", source.get("source_label"),
                  source.get("document_id"), source.get("page_or_section"))
        check_known_answer(response)
        print(f"TOP-{top_k}: PASS")

    print("ANSWER CONSISTENCY GUARD: PASS (known-answer smoke test only)")


if __name__ == "__main__":
    main()
