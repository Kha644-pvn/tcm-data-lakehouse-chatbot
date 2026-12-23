"""Conservative, *non-semantic* safety guard for model answer consistency.

This module does not verify truth or source entailment. It only prevents the
specific contradictory pattern: a factual answer with citations followed by
an assertion that the retrieved evidence is insufficient.
"""
from __future__ import annotations

import re
import unicodedata


ABSTAIN_FORMS = {
    "khong tim thay du bang chung trong tai lieu duoc truy xuat",
    "khong tim thay du bang chung trong tai lieu duoc truy xuat de tra loi cau hoi nay",
    "khong co du bang chung trong tai lieu duoc truy xuat",
    "chua co du bang chung da duoc truy xuat de tra loi cau hoi nay",
    "khong du bang chung de tra loi cau hoi nay",
    "khong tim thay thong tin phu hop trong tai lieu duoc truy xuat",
}

ABSTAIN_MARKERS = (
    "khong tim thay du bang chung",
    "khong co du bang chung",
    "chua co du bang chung",
    "khong du bang chung",
    "khong tim thay thong tin phu hop",
)


def normalized_plain(value: str) -> str:
    text = str(value or "").casefold().replace("đ", "d")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"\[[^]]+\]", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def classify_answer_consistency(answer: str, cited_labels: list[str]) -> str:
    """Return normal / pure_abstention / mixed_answer_and_abstention.

    When unsure, prefer mixed (requiring a retry or manual review) over
    silently accepting or deleting a possibly unsupported assertion.
    """
    normalized = normalized_plain(answer)
    has_abstention = any(marker in normalized for marker in ABSTAIN_MARKERS)
    if not has_abstention:
        return "normal"
    if not cited_labels and normalized in ABSTAIN_FORMS:
        return "pure_abstention"
    return "mixed_answer_and_abstention"
