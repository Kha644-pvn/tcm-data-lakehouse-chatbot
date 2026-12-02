"""Resolve requests for reviewed chapters of the community YHCT textbook."""
from dataclasses import dataclass
import re

from rag.answer_output_guard import fold


CHAPTERS = {
    "cam mao": "Cảm mạo",
    "dau dau": "Đau đầu",
    "mat ngu": "Mất ngủ",
    "di tinh": "Di tinh",
    "dau bung": "Đau bụng",
    "non mua": "Nôn mửa",
    "tao bon": "Táo bón",
    "kiet ly": "Kiết lỵ",
    "dau da day": "Đau dạ dày",
    "ia chay": "Ỉa chảy",
    "tieu chay": "Ỉa chảy",
    "phu thung": "Phù thũng",
    "dau lung": "Đau lưng",
    "dau khop": "Đau khớp",
    "ho do noi thuong": "Ho do nội thương",
}
BOOK = re.compile(r"\b(?:sach|tai lieu|giao trinh)\b")
SECTION = re.compile(r"\b(?:muc|phan|chuong)\b")
ASPECT = re.compile(
    r"\b(?:phan biet|phan loai|duoc chia|chia thanh|(?:dang|kieu|the)(?: \w+){0,4} nao|the benh|"
    r"nao va|ra sao|trieu chung|dau hieu|bieu hien|nguyen nhan|phap tri|"
    r"la gi|giai thich|noi ve van de gi|de cap gi)\b"
)
PATIENT_TREATMENT = re.compile(
    r"\b(?:(?:nen|co nen) (?:tu |tim |thu )*(?:uong|dung|tim|lay|chua)|"
    r"ke (?:don|toa)|thuoc (?:cho toi|cho em|minh nen)|"
    r"(?:toi|minh|em|tui) (?:uong|dung) (?:thuoc|bai thuoc) (?:gi|nao))\b"
)
TREATMENT = re.compile(r"\b(?:dieu tri|phap tri|bai thuoc)\b")
FORMULA_DETAILS = re.compile(r"\b(?:gom (?:nhung )?vi|thanh phan|luu y|cac vi)\b")
FORMULA_REFERENCE = re.compile(r"\b(?:bai thuoc|phuong thuoc|toa thuoc) (?:do|nay|vua nhac|vua neu)\b")
SOURCE_OVERRIDE = re.compile(r"\b(?:src-\d+|trang(?: pdf| in)? \d+|source[- ]\d+)\b")
LUNG_YIN = "Ho do nội thương thể phế âm hư"


@dataclass(frozen=True)
class ChapterRequest:
    topic: str
    topics: tuple[str, ...]
    follow_up: bool = False

    @property
    def query(self):
        return f"Đối chiếu mục {' và '.join(self.topics)} trong giáo trình YHCT."


def reference_request(question, *, previous_topic="", formula_source=False):
    text = fold(question)
    if PATIENT_TREATMENT.search(text) or SOURCE_OVERRIDE.search(text):
        return None
    if FORMULA_REFERENCE.search(text) and FORMULA_DETAILS.search(text):
        if formula_source and fold(previous_topic) == fold(LUNG_YIN):
            return ChapterRequest(LUNG_YIN, ("Phế âm hư - thành phần",), follow_up=True)
        return None
    if not BOOK.search(text):
        return None
    if "phe am hu" in text and TREATMENT.search(text) and (
        "ho do noi thuong" in text or fold(previous_topic) in {"ho do noi thuong", fold(LUNG_YIN)}
    ):
        return ChapterRequest(LUNG_YIN, (LUNG_YIN,), "ho do noi thuong" not in text)
    if not ASPECT.search(text):
        return None
    if "ho do ngoai cam" in text and "ho do noi thuong" in text and "khac nhau" in text:
        topic = "Ho do ngoại cảm và ho do nội thương"
        return ChapterRequest(topic, (topic,))
    if "kiet ly" in text and re.search(r"\b(?:tieu chay|ia chay)\b", text) and "phan biet" in text:
        return ChapterRequest("Kiết lỵ và ỉa chảy", ("Kiết lỵ", "Ỉa chảy"))
    quoted = re.findall(r"[“\"‘]([^”\"’]{2,70})[”\"’]", question)
    named = {CHAPTERS[fold(title)] for title in quoted if fold(title) in CHAPTERS}
    if not named and (SECTION.search(text) or "ho do noi thuong" in text):
        matches = sorted(
            (alias for alias in CHAPTERS if re.search(rf"\b{re.escape(alias)}\b", text)), key=len, reverse=True,
        )
        strongest = [alias for i, alias in enumerate(matches)
                     if not any(re.search(rf"\b{re.escape(alias)}\b", other) for other in matches[:i])]
        named = {CHAPTERS[alias] for alias in strongest}
    if len(named) == 1:
        topic = next(iter(named))
        return ChapterRequest(topic, (topic,))
    return None
