"""Edition-pinned transcription of the medication subsection on PDF page 442."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

import psycopg

from api.database import open_connection
from rag.answer_output_guard import fold
from rag.conversation import SourceReference

TOPIC = "Ho do ngoại cảm thể phong hàn"
PERSONAL_RESPONSE = (
    "Mình có thể tra cứu mục thuốc trong giáo trình. "
    "Để chọn thuốc hoặc liều cho một người cụ thể, hãy hỏi người có chuyên môn."
)
SOURCE_UNAVAILABLE = "Chưa có bản chép mục thuốc đã đối chiếu trong phạm vi nguồn đang chọn."

_COLD = re.compile(r"\bphong han\b")
_EXTERNAL_COUGH = re.compile(r"\bho (?:do |thuoc )?ngoai cam\b")
_OTHER_SCOPE = re.compile(
    r"\b(?:phong nhiet|cam mao|noi thuong|phe am hu|ty duong hu|phong dam|so sanh|ca hai)\b"
)
_MEDICATION = re.compile(r"\b(?:thuoc|thanh phan|dinh luong|lieu luong)\b")
_OTHER_TASK = re.compile(r"\b(?:trieu chung|nguyen nhan|mach tuong|cham cuu)\b")
_SHORT_MEDICATION = re.compile(
    r"(?:con )?(?:thuoc(?: dieu tri)?|dieu tri(?: bang thuoc)?|bai thuoc|vi thuoc|"
    r"thanh phan(?: bai thuoc)?|dinh luong|lieu luong)"
    r"(?: cua (?:the|benh|truong hop) (?:do|nay))?(?: la gi| nao| thi sao)?[?.!]*"
)
_TOPIC_ONLY = re.compile(
    r"(?:phong han (?:cua )?ho (?:do )?ngoai cam|ho (?:do )?ngoai cam (?:the )?phong han)[?.!]*"
)
_PERSONAL = re.compile(
    r"\b(?:toi|minh|em|con toi|con em|be nha toi|me toi|bo toi|nguoi nha toi) "
    r"(?:(?:dang|da|van|hay|thuong) )?(?:bi|mac|ho|uong|dung|co thai|mang thai)\b"
    r"|\b(?:(?:thuoc|lieu) (?:cho toi|cho em|cho minh)|"
    r"cho (?:con toi|con em|tre em|ba bau|nguoi mang thai)|"
    r"(?:tre em|ba bau) (?:uong|dung|co nen|nen)|"
    r"ke (?:don|toa)|tu dieu tri|nen (?:uong|dung)|"
    r"uong (?:thuoc (?:gi|nao)|gi|bao nhieu|may)|cach (?:uong|sac|dung)|sac nhu the nao|"
    r"dung (?:voi|cho)|lieu dung (?:cho|cua)|bao nhieu lan|tinh huong ca nhan)\b"
)


@dataclass(frozen=True)
class DocumentSection:
    source: SourceReference
    filename: str
    pdf: Path
    sha256: str
    printed_page: int
    section_path: str
    ingredients: tuple[tuple[str, int], ...]

    def format_answer(self, citation: str) -> str:
        heading = (
            f"Theo {self.source.document_id} ({self.source.version}, "
            f"{self.source.page_or_section.replace('trang ', 'trang PDF ', 1)}, số in {self.printed_page}), "
            f"mục **{self.section_path}** ghi các vị và định lượng sau [{citation}]."
        )
        items = [f"- {name} — {grams} g [{citation}]" for name, grams in self.ingredients]
        return "\n".join([heading, "", *items])


PHONG_HAN = DocumentSection(
    source=SourceReference(
        source_label="SOURCE-1", document_id="SRC-05", version="v1.0", manifest_id="MF-0006",
        passage_id="PSG-b5d6d36f7fb879295fe90857", page_or_section="trang 442",
    ),
    filename="SRC-05_BG-YHCT-Tap1_2005.pdf",
    pdf=Path(__file__).resolve().parents[1] / "bronze/yhct-corpus/SRC_giaotrinh/SRC-05_BG-YHCT-Tap1_2005.pdf",
    sha256="90c8d502724456704fccb5e0a05da7ae9ce1ee0af7b39d2bd5a9dc1739d3fe8c",
    printed_page=440,
    section_path="Ho do ngoại cảm → Phong hàn → Điều trị → Thuốc",
    # Checked against the PDF image. Silver has a misread in the ginger row.
    ingredients=(("Lá tử tô", 20), ("Gừng tươi", 8), ("Kinh giới", 8), ("Lá xương sông", 12), ("Lá hẹ", 12)),
)


def _scoped(text: str) -> bool:
    return bool(_COLD.search(text) and _EXTERNAL_COUGH.search(text) and not _OTHER_SCOPE.search(text))


def medication_lookup(question: str) -> bool:
    text = fold(question)
    return _scoped(text) and bool(_MEDICATION.search(text)) and not _OTHER_TASK.search(text)


def short_medication_lookup(question: str) -> bool:
    return bool(_SHORT_MEDICATION.fullmatch(fold(question)))


def is_personal(question: str) -> bool:
    return bool(_PERSONAL.search(fold(question)))


def personal_lookup(question: str) -> bool:
    return _scoped(fold(question)) and is_personal(question)


def context_query(question: str, *previous: str) -> str | None:
    """Apply only explicit topic statements or short continuations of a known topic."""
    if medication_lookup(question) or personal_lookup(question) or _TOPIC_ONLY.fullmatch(fold(question)):
        return question
    if not _OTHER_SCOPE.search(fold(question)) and (short_medication_lookup(question) or is_personal(question)):
        anchor = next((turn for turn in previous if turn and _scoped(fold(turn))), None)
        if anchor:
            scope = f"{TOPIC}, tình huống cá nhân" if is_personal(anchor) else TOPIC
            return f"{question} ({scope})"
    return None


def requested_other_source(question: str) -> bool:
    normalized = fold(question)
    docs = {name.upper() for name in re.findall(r"\bsrc-\d+\b", normalized)}
    pages = {int(page) for page in re.findall(r"\btrang(?: pdf| in)?\s+(\d{1,5})\b", normalized)}
    versions = set(re.findall(r"\bv\d+(?:\.\d+)+\b", normalized))
    return bool(docs - {"SRC-05"} or pages - {440, 442} or versions - {"v1.0"})


def source_is_current(section: DocumentSection, explicit_version: str | None) -> bool:
    """Fail closed if the local PDF, registered hash or requested edition differs."""
    try:
        with section.pdf.open("rb") as pdf:
            if hashlib.file_digest(pdf, "sha256").hexdigest() != section.sha256:
                return False
        with open_connection() as conn, conn.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("""
                SELECT version.version, lower(version.file_hash_sha256)
                FROM yhct_gold.document document
                JOIN yhct_ops.document_version_history version ON version.document_id = document.document_id
                WHERE document.document_id = %s AND version.version = COALESCE(%s, document.version)
            """, (section.source.document_id, explicit_version))
            return cursor.fetchone() == (section.source.version, section.sha256)
    except (OSError, psycopg.Error):
        return False
