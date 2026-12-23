"""Conservative, narrow output checks for a Vietnamese YHCT research chatbot.

Catches some malformed, unfinished and source-inconsistent language. This is
not medical verification, entailment, factuality evaluation or a substitute
for reviewing the original PDF. Never labels a response medically verified.
"""
from __future__ import annotations

import re
import unicodedata

LABEL = re.compile(r"\[\s*SOURCE-\d+\s*\]", re.IGNORECASE)
TEMPLATE = re.compile(
    r"\[\s*(?:/?TABLE|TITLE(?:\s+[^]]*)?|ROW(?:\s+[^]]*)?|"
    r"COLUMN(?:\s+[^]]*)?|CONTENT(?:\s+[^]]*)?)\s*\]",
    re.IGNORECASE,
)
BLOCK = re.compile(r"\[SOURCE-(\d+)\]\s*\n", re.IGNORECASE)
DANGLING = re.compile(
    r"\b(?:tang|giam|do|va|hoac|gom|bao gom|khi|vi|de|voi|"
    r"sau|truoc|nhu|la|tai|trong|o|gay|co the|can|theo)\s*$"
)


def fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value).lower().replace("đ", "d"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text).strip()


def read_evidence_blocks(context: str) -> dict[str, str]:
    """Read exact SOURCE-labelled blocks produced by rag.context_builder."""
    text = str(context or "")
    matches = list(BLOCK.finditer(text))
    blocks: dict[str, str] = {}
    for idx, match in enumerate(matches):
        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[match.end():next_start]
        if "Content:\n" in block:
            block = block.split("Content:\n", 1)[1]
        blocks[f"SOURCE-{int(match.group(1))}"] = block.strip()
    return blocks


def _clinical_signs(normalized: str):
    """High-specificity phrases only; never claim completeness.

    Match from 2 to 3 tokens after an anatomical/sign anchor. A generic
    symptom such as 'đau lưng' is not sufficient for source entailment.
    """
    for match in re.finditer(r"\breu luoi\s+(?:trang|vang|do|den)(?:\s+(?:mong|day|nhay))?\b", normalized):
        yield match.group(0)
    for match in re.finditer(r"\bmach\s+(?:phu|tram|hoat|te|huyen|sap|sac|khau|tri|nhanh)(?:\s+(?:khan|huyen|sap|sac|te|tri|nhanh|hoat))?\b", normalized):
        yield match.group(0)


def check_answer_output(
    *, answer: str, query: str, citations: list[str], context: str
) -> list[str]:
    """Return warnings requiring another generation or human review.

    Successful empty result means only 'no detected errors', NOT factuality.
    """
    issues: list[str] = []
    raw = str(answer or "").strip()
    if not raw:
        return ["empty_answer"]

    if TEMPLATE.search(raw):
        issues.append("unrendered_template_markup")

    # Remove citations AND trailing punctuation before inspecting the last words.
    # An Ollama answer can end with "đau tăng [SOURCE-1].", where the dot
    # after the citation previously masked the unfinished clause. The last
    # meaningful words, not the presence of punctuation, determine this check.
    without_labels = LABEL.sub("", raw).strip()
    tail = re.sub(r"[\s.,;:!?…:)\]]+$", "", without_labels).strip()
    # This remains a narrow heuristic; it does not prove factual support.
    if tail and DANGLING.search(fold(tail)):
        issues.append("unfinished_statement")

    # A cause cannot be explained solely as 'due to [the same target condition]'.
    query_fold = fold(query)
    match = re.search(
        r"\bnguyen nhan\s+(?:gay|cua)\s+(.+?)\s+(?:la gi|do dau)\??$",
        query_fold,
    )
    if match:
        condition = re.sub(r"\s+", " ", match.group(1)).strip(" ?")
        variants = {condition} if condition else set()
        tokens = condition.split()
        # Common reversed two-word names, e.g. "ứ huyết" / "huyết ứ".
        # This remains a heuristic and may flag rare legitimate constructions.
        if len(tokens) == 2:
            variants.add(" ".join(reversed(tokens)))
        answer_fold = fold(without_labels)
        if any(re.search(r"\bdo\s+" + re.escape(v) + r"\b", answer_fold) for v in variants):
            issues.append("circular_cause_explanation")

    source_texts = read_evidence_blocks(context)
    combined = fold(" ".join(source_texts.get(label, "") for label in citations))
    if citations and not combined:
        issues.append("missing_cited_evidence_text")
    elif combined:
        for sign in sorted(set(_clinical_signs(fold(without_labels)))):
            if sign not in combined:
                issues.append("unsupported_clinical_descriptor:" + sign)

    return issues
