"""Export candidate evidence from 7 newly indexed source PDFs.
Run from project root: python -m rag.export_eval_candidates
This does NOT auto-generate gold questions/medical answers.
"""

import re
from pathlib import Path

from deltalake import DeltaTable

TARGETS = ["SRC-01", "SRC-02", "SRC-03", "SRC-04", "SRC-07", "SRC-08", "SRC-09"]
OUTPUT = Path("rag/eval_evidence_candidates_7sources.md")
KEYWORDS = (
    "triệu chứng", "điều trị", "nguyên nhân", "phòng bệnh", "công dụng",
    "chủ trị", "định nghĩa", "chẩn đoán", "tác dụng", "thành phần",
    "bài thuốc", "sử dụng", "liều lượng", "y học cổ truyền",
)


def page_number(value):
    match = re.search(r"\d+", str(value))
    return int(match.group(0)) if match else 10**9


def quality_score(text):
    lower = text.lower()
    return (
        10 * sum(phrase in lower for phrase in KEYWORDS)
        + min(len(text), 2500) / 200
        - (20 if "\ufffd" in text else 0)
    )


def main():
    df = DeltaTable("delta-tables/silver_cleaned").to_pandas()
    sections = [
        "# Candidate evidence for the nine-source YHCT evaluation",
        "",
        "These are source excerpts, NOT verified answer keys.",
        "Validate source text and physical PDF page before writing each question.",
        "Use two questions per newly added document if content is usable.",
        "",
    ]
    for document_id in TARGETS:
        rows = df[df["document_id"] == document_id].copy()
        if rows.empty:
            raise RuntimeError(f"{document_id}: no Silver passages")
        rows["_number"] = rows["page_or_section"].map(page_number)
        rows = rows.sort_values("_number").reset_index(drop=True)
        candidates = []
        for _, r in rows.iterrows():
            value = r["cleaned_text"]
            txt = "" if value is None else str(value).strip()
            if len(txt) >= 250:
                candidates.append((str(r["page_or_section"]), txt))
        if len(candidates) < 2:
            raise RuntimeError(f"{document_id}: insufficient readable evidence")
        # One selection from each half to avoid choosing near-identical pages.
        middle = max(1, len(candidates) // 2)
        halves = [candidates[:middle], candidates[middle:]]
        selections = [max(group, key=lambda item: quality_score(item[1])) for group in halves]
        sections += [f"## {document_id}", ""]
        for index, (page, passage) in enumerate(selections, start=1):
            safe_excerpt = passage[:1600].replace("\x00", " ")
            sections += [
                f"### Candidate {index}: {page} (PDF physical page)",
                "", "```text", safe_excerpt, "```", "",
                "Suggested authoring: choose a factual question answered by this excerpt; ",
                "verify its answer and page in the original PDF; record short evidence terms.",
                "",
            ]
        print(f"{document_id}: 2 candidate pages selected")
    OUTPUT.write_text("\n".join(sections), encoding="utf-8")
    print(f"Saved: {OUTPUT}")
    print("CANDIDATE EVIDENCE EXPORT: PASS")


if __name__ == "__main__":
    main()
