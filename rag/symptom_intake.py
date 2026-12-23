"""Collect a short symptom history without constructing a diagnosis or prescription."""
from dataclasses import dataclass
import re
from typing import Literal
import unicodedata

from rag.answer_output_guard import fold
from rag.community_question import reference_request
from rag.medical_guidance import care_guidance
from rag.section_question import disease_comparison, ingredient_question, ingredient_uses, section_question, topic_declaration


SYMPTOMS = {
    "ho": r"ho",
    "đau bụng": r"dau bung|bung dau|dau (?:tren|duoi) ron|bung quan",
    "đau đầu": r"dau dau|nhuc dau",
    "đau ngực": r"dau nguc|tuc nguc|nang nguc",
    "khó thở": r"kho tho|hut hoi|tho doc|tho gap|tho khong noi",
    "sốt": r"sot|nong ran",
    "đau họng": r"dau hong|rat hong|hong rat",
    "nghẹt mũi": r"nghet mui|tac mui|so mui|chay (?:nuoc )?mui",
    "ớn lạnh": r"on lanh|gai nguoi|lanh run|so lanh",
    "buồn nôn": r"buon non|non|oi",
    "tiêu chảy": r"tieu chay|ia chay|di ngoai long",
    "chóng mặt": r"chong mat|choang|xay xam",
    "đau lưng": r"dau lung|nhuc lung|dau that lung",
    "mất ngủ": r"mat ngu|kho ngu|khong ngu duoc|ngu khong duoc|trat troc",
    "mệt mỏi": r"met|ue oai|lu du|kiet suc|nguoi yeu",
}
REFERENCE_FOCUSES = frozenset({"ho", "đau đầu", "đau bụng", "buồn nôn", "tiêu chảy", "đau lưng", "mất ngủ"})

PEOPLE = r"toi|minh|em|tui|tao|con toi|be nha(?: toi| em)?|me toi|ba toi|bo toi|ong toi|ban toi"
PERSON = re.compile(rf"\b(?:{PEOPLE})\b")
PATIENT = re.compile(
    rf"\b(?:{PEOPLE})(?: (?:dang|da|hay|van|moi|vua|cu|thuong)){{0,2}} (?:bi|mac|co trieu chung)\b"
)
HEALTH_CONCERN = re.compile(
    r"\b(?:trong nguoi kho chiu|trong nguoi khong on|nguoi khong on|khong khoe|khoe khong binh thuong|"
    r"co phai (?:em|minh|toi|tui) (?:bi|mac)|(?:bi|mac) benh gi|"
    r"(?:minh|toi|em|tui) bi sao|co phai bi|co phai mac)\b"
)
TIME_CUE = re.compile(r"\b(?:dao nay|gan day|may (?:hom|ngay|tuan) nay|hom nay|sang day|suot|lien tuc)\b")
ONSET = re.compile(
    r"\b(?:(?:\d{1,4}(?:[.,]\d+)?|mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi|vai|nua)"
    r"\s*(?:phut|gio|hom|ngay|tuan|thang|nam)|(?:sang|trua|chieu|toi|dem|hom) (?:qua|nay)|"
    r"tu hom kia|tu dem kia|vua moi bat dau|moi bi luc nay)\b"
)
UNKNOWN = re.compile(r"^(?:khong (?:ro|biet|nho|chac)|chua ro|khong muon tra loi)(?: nua| a| nha)?[.! ]*$")
CARE_REQUEST = re.compile(
    r"\b(?:ke (?:don|toa)|tu dieu tri|nen (?:uong|dung)|uong (?:thuoc (?:gi|nao)|gi|bao nhieu)|"
    r"dung thuoc (?:gi|nao) cho (?:toi|minh|em|tui|be|con|me|bo)|"
    r"thuoc(?: dieu tri)? (?:cho|cua) (?:toi|em|minh|tui)|"
    r"lieu (?:cho toi|cho em|cho minh))\b"
)
MEDICATION_USE = re.compile(r"\b(?:co(?: the| nen)?|nen) (?:uong|dung|them) .{1,70} (?:duoc )?khong\b")
PERSONAL_TREATMENT_CHECK = re.compile(r"[,;]\s*[^,;.!?]{1,65} (?:chua|tri|dieu tri) (?:duoc )?khong\b")
SELF_USE = re.compile(
    rf"\b(?:{PEOPLE}|be|tre em|ba bau|me bau|phu nu mang thai|nguoi benh) "
    r"(?:co(?: the| nen)?|nen) (?:uong|dung|them)\b"
)
NEGATION = re.compile(r"\b(?:khong|chang|chua|het)(?: (?:he|bi|co|thay|con|cam thay)){0,2}\s*$")
UNABLE_TO_BREATHE = r"khong tho (?:duoc|noi)|tho khong (?:duoc|noi)|kho tho (?:du doi|nghiem trong)|nghet tho|tim tai"
NEUROLOGICAL = (
    r"meo mieng|mieng meo|noi kho|kho noi|noi khong ro|noi ngong|"
    r"yeu (?:mot ben|nua nguoi|tay|chan)|liet (?:mot ben|nua nguoi)"
)
SUDDEN = re.compile(r"\b(?:dot ngot|dot nhien|tu dung|tu nhien|bong dung|bong nhien|vua moi|bat ngo)\b")

FACET = r"trieu chung|bieu hien|dau hieu|nguyen nhan"
ASK_TAIL = r"la gi|gom (?:nhung )?gi|gom nhung nao|duoc mo ta (?:nhu the nao|ra sao)|nhu the nao|the nao|ra sao|gi|nao|do dau"
LEAD = r"(?:(?:theo (?:tai lieu|giao trinh|sach)|cho (?:toi |minh |em )?(?:hoi|biet)|xin hoi)[,:]?\s+)*"
REFERENCE_START = re.compile(
    rf"^{LEAD}(?P<facet>{FACET})(?: thuong gap)? "
    rf"(?:(?:cua|ve|gay ra|gay|doi voi|o) )?(?P<target>.+?)(?: (?:{ASK_TAIL}))?$"
)
REFERENCE_END = re.compile(
    rf"^{LEAD}(?P<target>.+?) (?:(?:(?:thuong )?co|gom) (?:nhung |cac )?|(?:thuong )?)"
    rf"(?P<facet>{FACET})(?: (?:{ASK_TAIL}))?(?: (?:trong|theo) (?:sach|tai lieu|giao trinh))?$"
)
CAUSE = re.compile(
    rf"^{LEAD}(?:(?:vi sao|tai sao) (?:lai )?(?:(?:bi|mac) )?(?P<target>.+?)(?: (?:xay ra|hay gap))?|"
    r"(?P<subject>.+?) (?:do dau|do nguyen nhan nao))$"
)
UNBOUND = re.compile(r"^(?:(?:benh|chung|the|truong hop) )?(?:nay|do|gi|nao|la gi|cua|benh|chung|the|truong hop)$")
REFERENCE_DRUG = re.compile(
    r"\b(?:(?:bai )?thuoc (?:dieu tri|chua|tri) (?!benh (?:nay|do)\b|la gi\b|gi\b|nao\b)\w+|"
    r".{2,80} co (?:bai )?thuoc (?:dieu tri )?(?:gi|nao)\b)"
)
SHORT_DRUG = re.compile(r"(?:con |vay )?(?:bai |vi )?thuoc(?: dieu tri)?"
                        r"(?: (?:cua |cho )?benh (?:nay|do))?(?: la gi| gi| nao| thi sao)?[?.!]*")
DOCUMENT = re.compile(r"\b(?:theo|trong) (?:giao trinh|tai lieu|sach)\b|\b(?:tai lieu|giao trinh|sach) (?:mo ta|ghi|neu|noi)\b")

URGENT = (
    "Các dấu hiệu bạn vừa mô tả có thể cần cấp cứu. Hãy gọi số cấp cứu tại nơi bạn ở ngay "
    "hoặc nhờ người bên cạnh gọi giúp. Nếu ở Việt Nam, gọi **115**. Đừng chờ trả lời thêm qua chat."
)
CARE = "Cần thăm khám để xác định nguyên nhân của các triệu chứng bạn mô tả."
PERSONAL_MEDICATION = "Việc chọn thuốc hoặc liều cho một người cụ thể cần người có chuyên môn đánh giá trực tiếp."

DETAILS = {
    "ho": (r"ho khan|co dom|ho dom|ho uot|khong (?:co )?dom|dom (?:mau )?(?:vang|xanh|trang|trong|den|nau|nhieu|long|dac)",
           "Bạn ho khan hay có đờm?"),
    "đau bụng": (r"(?:tren|duoi|quanh|gan) ron|bung (?:tren|duoi|giua|phai|trai)|ben (?:phai|trai)|thuong vi|ha vi",
                 "Bạn đau bụng ở vị trí nào, chẳng hạn trên rốn, dưới rốn hay lệch một bên?"),
    "đau đầu": (r"thai duong|sau gay|tran|dinh dau|nua dau|mot ben|hai ben",
                "Bạn đau ở vị trí nào trên đầu và cảm giác đau như thế nào?"),
    "sốt": (r"\d{2}(?:[.,]\d+)?\s*(?:do|°c)|chua do", "Bạn đã đo nhiệt độ chưa, và nếu có thì đo được bao nhiêu độ?"),
}
GENERAL_DETAIL = (
    r"am i|tung con|nhieu hon|nang hon|nhe hon|kem theo|ve dem|buoi (?:sang|toi)|lien tuc|lan ra|sau khi an|khi nam",
    "Triệu chứng thay đổi vào lúc nào hoặc có dấu hiệu nào khác đi kèm?",
)


@dataclass(frozen=True)
class SymptomState:
    notes: tuple[str, ...] = ()
    focus: str | None = None
    filled: frozenset[str] = frozenset()
    pending: str | None = None
    questions: int = 0
    urgent: bool = False


@dataclass(frozen=True)
class IntakeReply:
    status: Literal["needs_clarification", "insufficient_context", "urgent_care"]
    answer: str
    state: SymptomState
    review_ready: bool = False


def _has(text, pattern):
    return bool(re.search(rf"\b(?:{pattern})\b", text))


def _first_present(text, pattern):
    for found in re.finditer(rf"\b(?:{pattern})\b", text):
        if (not NEGATION.search(text[:found.start()].rsplit(",", 1)[-1])
                and not re.match(r" (?:khong|hay khong)(?:[?.!, ]|$)", text[found.end():])):
            return found
    return None


def _present(text, pattern):
    return _first_present(text, pattern) is not None


def reference_subject(question: str) -> str | None:
    """Resolve common standalone educational phrasings, including unaccented input."""
    original = " ".join(unicodedata.normalize("NFC", question).split()).rstrip("?.! ")
    text = fold(original)
    match = REFERENCE_START.fullmatch(text) or REFERENCE_END.fullmatch(text) or CAUSE.fullmatch(text)
    if not match:
        return None
    field = "target" if match["target"] else "subject"
    target = match[field]
    if (len(target) > 120 or UNBOUND.fullmatch(target) or PERSON.search(target)
            or TIME_CUE.match(target) or HEALTH_CONCERN.search(target)
            or re.search(r"\b(?:la|va|hoac)$", target)):
        return None
    start, end = match.span(field)
    return (original[start:end] if len(original) == len(text) else target).strip()


def reference_scope(question: str) -> tuple[str, ...]:
    subject = reference_subject(question)
    return tuple(re.split(r"\s+(?:thể|the)\s+", subject, maxsplit=1, flags=re.I)) if subject else ()


def _urgent(text):
    if _present(text, UNABLE_TO_BREATHE) or _present(text, r"bat tinh|mat y thuc|dau nguc (?:du doi|nghiem trong)"):
        return True
    if _present(text, r"(?:dau|tuc|nang) nguc") and _present(text, SYMPTOMS["khó thở"]):
        return True
    return bool(SUDDEN.search(text) and _present(text, NEUROLOGICAL))


def assess_symptoms(
    question: str, previous: SymptomState | None = None, *, force_intake: bool = False,
    academic_relation: bool = False,
) -> IntakeReply | None:
    """Return a follow-up or care message, or let an independent lookup proceed."""
    text = re.sub(r"\b(?:ko|k|khum|hok)\b", "khong", fold(question))
    text = re.sub(r"(^|,\s*|\b(?:dao nay|may hom nay) )e(?=\s)", r"\1em", text)
    onset = bool(ONSET.search(text))
    symptoms = [name for name, pattern in SYMPTOMS.items() if _present(text, pattern)]
    personal_med = bool(CARE_REQUEST.search(text) or (previous and SHORT_DRUG.fullmatch(text)))
    prefixed_symptom = _has(
        text, rf"(?:{PEOPLE})(?: (?:dang|hay|van|cu|moi|rat|thay|co|bi|khong)){{0,3}} "
        rf"(?:{'|'.join(SYMPTOMS.values())})",
    )
    personal_report = bool(PATIENT.search(text) or HEALTH_CONCERN.search(text) or prefixed_symptom)
    personal_med = personal_med or bool(SELF_USE.search(text) or (
        personal_report and (MEDICATION_USE.search(text) or PERSONAL_TREATMENT_CHECK.search(text))
    ))
    section = section_question(question)
    ingredient = ingredient_question(question)
    explicit_reference = (academic_relation or reference_subject(question) or REFERENCE_DRUG.search(text) or DOCUMENT.search(text)
                          or (section and section.topic) or topic_declaration(question)
                          or (ingredient and ingredient.topic) or ingredient_uses(question) or disease_comparison(question))
    reviewed_request = reference_request(question)
    guidance = care_guidance(question)
    if guidance and guidance.emergency:
        return IntakeReply("urgent_care", guidance.text, SymptomState(urgent=True))
    if (previous and previous.urgent) or (_urgent(text) and (personal_report or not explicit_reference)):
        return IntakeReply("urgent_care", URGENT, SymptomState(urgent=True))
    if guidance and (not guidance.reference_may_follow or not reviewed_request):
        return IntakeReply("insufficient_context", guidance.text, previous or SymptomState())
    if reviewed_request and not personal_med:
        return None
    if explicit_reference and not personal_report and not personal_med:
        return None
    if _urgent(text):
        return IntakeReply("urgent_care", URGENT, SymptomState(urgent=True))
    if personal_med:
        return IntakeReply("insufficient_context", PERSONAL_MEDICATION, previous or SymptomState())
    if ingredient and previous:
        return IntakeReply("insufficient_context", PERSONAL_MEDICATION, previous)

    state = previous or SymptomState()
    supported = [name for name in symptoms if name in REFERENCE_FOCUSES]
    focus = state.focus or (
        min(supported, key=lambda name: _first_present(text, SYMPTOMS[name]).start())
        if supported else next(iter(symptoms), None)
    )
    detail_pattern, detail_question = DETAILS.get(focus, GENERAL_DETAIL)
    detail = _has(text, detail_pattern) or (focus not in DETAILS and len(symptoms) > 1)
    standalone_report = bool(symptoms and (
        onset or detail or TIME_CUE.search(text) or len(symptoms) > 1 or _has(text, r"benh (?:gi|nao)")
        or text.strip(" .?!") in {fold(name) for name in symptoms}
    ))
    if previous is None and not (personal_report or standalone_report or force_intake):
        return None

    unknown = bool(UNKNOWN.fullmatch(text))
    filled = set(state.filled)
    if focus:
        filled.add("focus")
    if onset:
        filled.add("onset")
    if detail:
        filled.add("detail")
    if state.pending:
        filled.add(state.pending)
    observation = " ".join(question.split())[:240]
    notes = state.notes
    if not unknown and observation and (
        personal_report or standalone_report or onset or detail or symptoms or force_intake
    ) and observation not in notes:
        notes = (*notes, observation)[-4:]

    observed = set(symptoms)
    for note in state.notes:
        observed.update(name for name, pattern in SYMPTOMS.items() if _present(fold(note), pattern))
    compare_now = bool(
        focus in REFERENCE_FOCUSES and 1 <= len(observed) <= 3
        and (personal_report or len(symptoms) > 1)
    )
    questions = {
        "focus": "Bạn đang thấy khó chịu nhất ở đâu và cảm giác đó như thế nào?",
        "onset": f"Bạn bắt đầu {focus} từ khi nào?" if focus else "Tình trạng này bắt đầu khi nào?",
        "detail": detail_question,
    }
    pending = next((key for key in questions if key not in filled), None)
    if pending and state.questions < len(questions):
        return IntakeReply("needs_clarification", questions[pending],
                           SymptomState(notes, focus, frozenset(filled), pending, state.questions + 1),
                           review_ready=compare_now)
    return IntakeReply("insufficient_context", CARE,
                       SymptomState(notes, focus, frozenset(filled), questions=len(questions)),
                       review_ready=focus in REFERENCE_FOCUSES and 1 <= len(observed) <= 3)
