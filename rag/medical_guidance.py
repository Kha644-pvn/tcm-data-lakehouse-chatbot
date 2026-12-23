"""Recognize a limited set of reported warning signs and return sourced care guidance."""

from dataclasses import dataclass
import re

from rag.answer_output_guard import fold


@dataclass(frozen=True)
class CareGuidance:
    text: str
    emergency: bool = False
    reference_may_follow: bool = False


STROKE = CareGuidance(
    "**Gọi cấp cứu ngay. Nếu ở Việt Nam, gọi 115.** Các dấu hiệu mới xuất hiện có thể là "
    "dấu hiệu đột quỵ. Khi gọi, báo các dấu hiệu và thời điểm bắt đầu nếu biết. Không cho "
    "người bệnh ăn, uống hoặc dùng thuốc, kể cả thuốc nam, trong lúc chờ cấp cứu. "
    "[Hướng dẫn sơ cứu của Bệnh viện Bạch Mai]"
    "(https://bachmai.gov.vn/bai-viet/so-cuu-dot-quy-tai-nha-nhung-thao-tac-%E2%80%9Csong-con%E2%80%9D-ban-can-biet"
    "?id=66dbd998-49e4-4350-b1c7-042985aa42e0)",
    emergency=True,
)
MALARIA = CareGuidance(
    "**Hãy đến cơ sở y tế sớm, tốt nhất trong hôm nay, để được khám và xét nghiệm.** "
    "Sốt kèm rét run có thể do sốt rét hoặc nhiều nguyên nhân khác. Hãy cho nhân viên y tế biết "
    "nếu gần đây bạn ở hoặc đi qua vùng có sốt rét. Đừng trì hoãn việc khám để thử thuốc nam ở nhà. "
    "[WHO về nhận biết và xét nghiệm sốt rét](https://www.who.int/news-room/questions-and-answers/item/malaria)"
)
JAUNDICE = CareGuidance(
    "**Hãy đưa người có dấu hiệu vàng da hoặc vàng lòng trắng mắt đi khám sớm, tốt nhất trong hôm nay.** "
    "Dấu hiệu này có nhiều nguyên nhân và cần được nhân viên y tế đánh giá. Đừng tự dùng bài thuốc nam "
    "hoặc đợi thuốc có tác dụng rồi mới đi khám. [NHS về vàng da](https://www.nhs.uk/conditions/jaundice/)"
)
CHILD_DIARRHOEA = CareGuidance(
    "**Hãy đưa bé đi khám ngay.** Đi ngoài nhiều lần và uống ít có thể dẫn đến mất nước. "
    "Tiểu ít hoặc tã ít ướt, khô miệng, mắt trũng và lừ đừ là các dấu hiệu cần lưu ý. "
    "Đưa bé đến khoa cấp cứu nếu bé khó đánh thức hoặc không uống được. "
    "Đừng trì hoãn việc khám để thử bài thuốc. "
    "[WHO về tiêu chảy và mất nước](https://www.who.int/news-room/fact-sheets/detail/Diarrhoeal-disease), "
    "[NHS về mất nước](https://www.nhs.uk/conditions/dehydration/)",
    reference_may_follow=True,
)
BLOODY_STOOL = CareGuidance(
    "**Nếu đi ngoài có máu, kể cả phân nhầy máu, hãy đi khám sớm để được đánh giá.** "
    "Đừng tự dùng thuốc để trì hoãn việc khám. "
    "[WHO về tiêu chảy có máu](https://www.who.int/news-room/fact-sheets/detail/Diarrhoeal-disease)",
    reference_may_follow=True,
)
VOMITING = CareGuidance(
    "Nếu nôn kéo dài hoặc bạn không giữ được nước, hãy đi khám. Khô miệng, tiểu ít và chóng mặt "
    "có thể là dấu hiệu mất nước. [NHS về nôn và tiêu chảy](https://www.nhs.uk/symptoms/diarrhoea-and-vomiting/), "
    "[NHS về mất nước](https://www.nhs.uk/conditions/dehydration/)",
    reference_may_follow=True,
)
SWELLING = CareGuidance(
    "Hãy đi khám nếu chân mới sưng mà không rõ nguyên nhân, sưng kéo dài hoặc nặng dần. "
    "Cần được đánh giá sớm nếu chỉ sưng một chân hoặc vùng sưng đau, nóng, đỏ. "
    "Nếu chân sưng kèm khó thở hoặc đau ngực, hãy gọi cấp cứu ngay. "
    "[NHS về sưng chân](https://www.nhs.uk/conditions/oedema/)",
    reference_may_follow=True,
)

_PATIENT = re.compile(r"\b(?:toi|minh|em|tui|be|tre|nguoi nha|nguoi than|nguoi benh)\b")
_POSSESSOR = r"(?:(?:cua )?(?:(?:bo|ba|cha|me|ong|con|be|vo|chong) )?(?:toi|minh|em|tui) )?"
SUDDEN = re.compile(r"\b(?:dot ngot|dot nhien|tu dung|tu nhien|bong dung|bong nhien|vua moi|bat ngo)\b")
_RECENT = re.compile(
    r"\b(?:dao nay|gan day|hom nay|hom qua|moi day|luc nay|vua moi|"
    r"may (?:hom|ngay) nay|tu (?:sang|chieu|toi)|tu \d+ (?:giay|phut|gio) (?:truoc|nay))\b"
)
_REPORT_END = re.compile(
    r"\b(?:(?:trong|theo) (?:phan|muc)|sach|tai lieu|giao trinh|"
    r"vi du|gia su|gia dinh|minh hoa|bai tap|dau hieu (?:nao|thuong gap)|"
    r"(?:hoc|tim hieu|nghien cuu) (?:ve|chu de|muc)|neu)\b"
)
_TOPIC_QUESTION = re.compile(r"\bla (?:dau hieu|trieu chung|bieu hien) (?:gi|cua)\b")
_NEGATION = re.compile(
    r"\b(?:khong|chang|chua|ko|khum|hok)(?: (?:he|bi|co|thay|con|cam thay|xuat hien)){0,3} $"
)
_STROKE_SIGNS = (
    r"meo (?:mieng|mat)|mieng meo|(?:xe|lech) (?:mat|mieng)",
    r"noi kho|kho noi|noi (?:ngong|liu diu|khong ro)|khong noi duoc",
    r"(?:te|yeu|liet) (?:mot ben|nua nguoi|(?:mot )?(?:tay|chan))|"
    r"(?:tay|chan) (?:mot ben )?(?:te|yeu|liet)",
)
_FEVER = r"sot"
_CHILLS = r"ret run|run ret|lanh run|run lanh|run cam cap"
_YELLOWING = (
    rf"vang (?:da|mat|long trang mat)|(?:da|mat|long trang mat) {_POSSESSOR}"
    r"(?:(?:cung|bi|hoi|chuyen|nga|bat dau) ){0,3}vang"
)
_CHILD = r"(?:be|tre)(?: (?:em|nho))?|con (?:toi|minh|em|tui)"
_DIARRHOEA = r"(?:tieu|ia) chay|(?:di ngoai|di tieu|di ia) (?:nhieu lan|lien tuc|(?:phan )?long)"
_DEHYDRATION = (
    r"uong (?:nuoc )?it|(?:bo|kem) bu|khong (?:chiu (?:bu|uong)|bu|uong duoc|uong nuoc(?! it))|"
    r"(?:di tieu|tieu|dai) it|ta it uot|kho mieng|mat trung|lu du"
)
_BLOOD_IN_STOOL = (
    r"(?:di (?:ngoai|tieu|ia)|phan|tieu chay) "
    r"(?:(?:co|ra|kem|lan|dinh|chat) ){0,2}(?:nhay )?mau"
)
_CARE_QUESTION = r"nen lam gi|phai lam gi|co can (?:di )?kham|co nguy hiem khong|xu ly (?:sao|the nao)"
_VOMITING = r"buon non|non|oi|non mua"
_SWELLING = (
    r"(?:chan|co chan|ban chan|mat ca chan) (?:(?:toi|minh|em|hay|bi|dang|hoi|thuong) ){0,4}(?:sung|phu)|"
    r"(?:sung|phu) (?:chan|co chan|ban chan|mat ca chan)"
)


def _present(text: str, pattern: str) -> bool:
    for match in re.finditer(rf"\b(?:{pattern})\b", text):
        before, after = text[:match.start()], text[match.end():]
        if not _NEGATION.search(before) and not re.match(r" (?:hay )?khong(?:[?.!, ]|$)", after):
            return True
    return False


def _acute_stroke_report(clause: str) -> bool:
    signs = sum(_present(clause, sign) for sign in _STROKE_SIGNS)
    return bool(signs and _present(clause, SUDDEN.pattern) or signs >= 2 and _RECENT.search(clause))


def care_guidance(question: str) -> CareGuidance | None:
    """Check clinical reports before lookup and add conditional safety notes when requested."""
    clauses = re.split(r"[.?!;]+", fold(question.replace("\n", ".")))
    reports = [_REPORT_END.split(clause, maxsplit=1)[0] for clause in clauses]
    reports = [report for report in reports if _PATIENT.search(report) or not _TOPIC_QUESTION.search(report)]
    reported = ". ".join(reports)
    personal = bool(_PATIENT.search(reported) or _RECENT.search(reported))
    if any(_acute_stroke_report(clause) for clause in reports):
        return STROKE
    if personal and _present(reported, _FEVER) and _present(reported, _CHILLS):
        return MALARIA
    if personal and _present(reported, _YELLOWING):
        return JAUNDICE
    if (_present(reported, _CHILD) and _present(reported, _DIARRHOEA)
            and _present(reported, _DEHYDRATION)):
        return CHILD_DIARRHOEA
    if (personal and _present(reported, _BLOOD_IN_STOOL)
            or any(_present(clause, _BLOOD_IN_STOOL) and _present(clause, _CARE_QUESTION)
                   for clause in clauses)):
        return BLOODY_STOOL
    if personal and _present(reported, _VOMITING):
        return VOMITING
    if personal and _present(reported, _SWELLING):
        return SWELLING
    return None
