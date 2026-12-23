"""Compare observed symptoms with reviewed educational excerpts."""
import logging
import re

from rag import document_transcription
from rag.answer_output_guard import fold
from rag.conversation import SourceReference
from rag.symptom_intake import SymptomState
from rag.section_question import SectionQuestion
from rag.treatment_lookup import answer_facet


LOG = logging.getLogger(__name__)
OUTER_COUGH = document_transcription.PHONG_HAN.source
INNER_COUGH = OUTER_COUGH.model_copy(update={
    "passage_id": "PSG-a9bc906e061a56304dbda777", "page_or_section": "trang 443",
})
SOURCE_KEYS = ("document_id", "version", "manifest_id", "page_or_section", "passage_id")
DRY_COUGH = re.compile(r"\b(?:ho khan|(?:khong|ko|k) (?:co )?dom)\b")
PRODUCTIVE_COUGH = re.compile(r"\b(?:ho dom|ho uot|co dom|dom (?:vang|xanh|trang|nhieu))\b")
COLOR = re.compile(r"\bdom (?:mau )?(?:vang|xanh|trang|trong|den|nau)\b")
CHILLS = re.compile(r"\b(?:so lanh|on lanh|ret run)\b")
CLINICAL_NOTE = (
    "Đây là đối chiếu tham khảo theo giáo trình. Bạn nên thăm khám bác sĩ để xác định nguyên nhân "
    "và thể bệnh của mình."
)
FOCUS_CHAPTERS = {"buồn nôn": "Nôn mửa", "tiêu chảy": "Ỉa chảy"}


def _scoped_source(ref: SourceReference, scope, document_ids) -> bool:
    return (
        (document_ids is None or ref.document_id in document_ids)
        and all(value is None or getattr(ref, key) == value for key, value in scope.items())
    )


def _reported_cough(state: SymptomState) -> str | None:
    for note in reversed(state.notes):
        wording = fold(note)
        if DRY_COUGH.search(wording):
            return "dry"
        if PRODUCTIVE_COUGH.search(wording) or COLOR.search(wording):
            return "productive"
    return None


def compare_symptoms(state: SymptomState, *, retrieve, method, document_ids, **scope) -> dict | None:
    """Return source-backed educational patterns for the symptom under discussion."""
    if not state.focus:
        return None
    if state.focus != "ho":
        chapter = FOCUS_CHAPTERS.get(state.focus, state.focus)
        request = SectionQuestion(chapter, "symptoms", chapter, patterns_requested=True)
        result = answer_facet(request, method=method, document_ids=document_ids, top_k=10, **scope)
        if result and result["status"] == "answered":
            return {**result, "answer_origin": "symptom_reference",
                    "answer": f"{result['answer']}\n\n{CLINICAL_NOTE}"}
        return None
    if not all(
        _scoped_source(ref, scope, document_ids) for ref in (OUTER_COUGH, INNER_COUGH)
    ):
        return None
    edition = document_transcription.PHONG_HAN
    if not document_transcription.source_is_current(edition, scope["version"]):
        return None

    sources = []
    for rank, ref in enumerate((OUTER_COUGH, INNER_COUGH), 1):
        try:
            package = retrieve(
                query_text="Chứng ho, nguyên nhân và dấu hiệu phân biệt các thể trong giáo trình",
                method=method, top_k=1, document_ids=document_ids,
                **ref.model_dump(include=set(SOURCE_KEYS) - {"page_or_section"}),
            )
        except (OSError, RuntimeError):
            LOG.warning("Could not retrieve reviewed cough reference", exc_info=True)
            return None
        source = next((
            item for item in package.get("sources", ())
            if item.get("file_name") == edition.filename
            and all(item.get(key) == getattr(ref, key) for key in SOURCE_KEYS)
        ), None)
        if source is None:
            return None
        sources.append({**source, "rank": rank, "source_label": f"SOURCE-{rank}"})

    cough = _reported_cough(state)
    if cough == "productive":
        observation = (
            "Ho có đờm xuất hiện trong mô tả của nhiều thể, gồm Phong hàn, Phong nhiệt và Tỳ dương hư "
            "[SOURCE-1] [SOURCE-2]."
        )
    elif cough == "dry":
        observation = (
            "Mục Phế âm hư trong sách mô tả ho khan kèm họng khô đau. Giáo trình dùng nhiều dấu hiệu "
            "để phân biệt các thể ho [SOURCE-1] [SOURCE-2]."
        )
    else:
        observation = "Giáo trình chia chứng ho thành nhóm ngoại cảm và nhóm nội thương [SOURCE-1]."

    notes = " ".join(map(fold, state.notes))
    missing = []
    if cough != "dry" and not COLOR.search(notes):
        missing.append("màu đờm")
    if not re.search(r"\bsot\b", notes):
        missing.append("tình trạng sốt")
    if not CHILLS.search(notes):
        missing.append("cảm giác sợ lạnh hoặc ớn lạnh")
    if not re.search(r"\b(?:gap lanh|mua ret|tang khi lanh)\b", notes):
        missing.append("mức độ ho khi gặp lạnh")
    follow_up = f"**Dấu hiệu cần làm rõ**\n\nCần thêm thông tin về {', '.join(missing)}.\n\n" if missing else ""

    return {
        "status": "answered", "answer_origin": "symptom_reference",
        "answer": (
            "**Đối chiếu với mục Ho trong giáo trình YHCT**\n\n"
            f"{observation}\n\n"
            "**Ho do ngoại cảm**\n\n"
            "- **Phong hàn:** Sốt, sợ lạnh, đau đầu, ho đờm lỏng, ngạt mũi và mạch phù. [SOURCE-1]\n"
            "- **Phong nhiệt:** Sốt, không sợ lạnh, khát, ho đờm vàng và mạch phù sác. [SOURCE-1]\n\n"
            "**Ho do nội thương**\n\n"
            "- **Phế âm hư:** Ho khan, họng khô đau, đôi khi ho ra máu và mạch sác. [SOURCE-2]\n"
            "- **Tỳ dương hư:** Ho nhiều đờm, ho tăng khi gặp lạnh, ăn kém và mạch trầm trì. [SOURCE-2]\n\n"
            f"{follow_up}{CLINICAL_NOTE}"
        ),
        "sources": sources, "citations": [item["source_label"] for item in sources],
        "result_count": len(sources), "citation_validation": "reviewed_passages_matched",
        "quality": {"passed": True, "ready_for_llm": False, "issues": []},
        "generation_attempts": 0,
    }
