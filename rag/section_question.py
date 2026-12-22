"""Recognize explicit requests for chapter sections and short follow-ups."""
from dataclasses import dataclass
import re
import unicodedata

from rag.answer_output_guard import fold

DOC_ID = re.compile(r"\bsrc-\d+\b", re.I)
QUERY_PAGE = re.compile(r"\btrang(?: pdf| in)?\s+(\d{1,5})\b")
QUERY_VERSION = re.compile(r"\bv\d+(?:\.\d+)+\b")
SOURCE_LABEL = re.compile(r"\b(?:source|nguon)[- ]\d+\b")
BOOK_SUFFIX = re.compile(r"\s+(?:theo|trong|tu|o)(?:\s+(?:nguon|tai lieu|sach|giao trinh|muc))?$")
LEAD = re.compile(r"^(?:(?:toi|minh|em) muon (?:biet|tra cuu|hoi) |cho (?:toi|minh|em) (?:biet|hoi) |"
                  r"xin hoi |theo (?:sach|tai lieu|giao trinh)[,:]? |(?:the |vay )?con )+")
PERSONAL = re.compile(
    r"\b(?:toi|minh|em|tui|nguoi nha|be nha|con toi|me toi|bo toi)"
    r"(?: (?:dang|hay|thuong|moi|vua|lai|da|van|cam thay)){0,3} (?:bi|mac|thay|dau|ho|sot|kho ngu)\b"
    r"|\b(?:thuoc dieu tri|ke (?:don|toa)|tu dieu tri)\b"
)
CAUSE = r"nguyen nhan"
SYMPTOMS = r"(?:trieu chung|bieu hien(?: lam sang)?|dau hieu)(?: thuong gap)?"
PATTERN_GROUP = r"(?:cac|nhung|tung|moi) the(?: benh)?"
PATTERN_SUBJECT = re.compile(rf"^(?:{PATTERN_GROUP}(?: (?:cua|o))?|the(?: benh)?)\s+")
PREVENTION = r"(?:(?:cach|bien phap) )?phong(?: benh| ngua| tranh| chong)?|du phong|ngan ngua"
KINDS = r"the(?: benh)?|dang|loai"
CLASSIFY = r"co |gom |(?:duoc )?chia (?:lam |thanh )?"
CLASSIFICATION = (
    rf"(?:(?:{CLASSIFY})?(?:may|bao nhieu|nhung|cac) (?:{KINDS})(?: nao)?|"
    rf"(?:{CLASSIFY})(?:{KINDS}) nao|cac the lam sang)"
)
PREFIXES = (
    ("cause", re.compile(rf"^(?:{CAUSE}(?: (?:gay(?: ra)?|cua|dan den))?|vi sao|tai sao)\s+")),
    ("prevention", re.compile(rf"^(?:lam sao de |cach de )?(?:{PREVENTION})\s+")),
    ("classification", re.compile(r"^(?:cac|nhung) the(?: benh| lam sang)? (?:cua |ve )?")),
    ("symptoms", re.compile(rf"^(?:nhung |cac )?{SYMPTOMS}(?: (?:cua|o|ve))?\s+")),
)
TAILS = (
    ("cause", re.compile(rf" (?:la )?(?:do dau|do {CAUSE} nao|co {CAUSE} gi|(?:co )?{CAUSE} (?:la )?gi)$")),
    ("prevention", re.compile(rf" (?:co )?(?:{PREVENTION})(?: nhu the nao| the nao| ra sao| nao| gi)?$")),
    ("classification", re.compile(rf" (?:{CLASSIFICATION})$")),
    ("symptoms", re.compile(rf" (?:co )?(?:nhung |cac )?{SYMPTOMS} (?:gi|nao|la gi|ra sao|nhu the nao|the nao)$")),
)
BARE = (
    ("cause", re.compile(rf"(?:{CAUSE}(?: (?:gay(?: ra)?|cua) (?:benh|chung|the)(?: (?:nay|do))?)?|do dau)"
                        r"(?: la gi| thi sao)?")),
    ("prevention", re.compile(rf"(?:{PREVENTION}|lam sao de phong)(?: (?:benh )?(?:nay|do))?"
                             r"(?: nhu the nao| the nao| ra sao| thi sao)?")),
    ("classification", re.compile(rf"(?:{CLASSIFICATION}|the benh|phan loai)(?: (?:cua )?benh (?:nay|do))?(?: thi sao)?")),
    ("symptoms", re.compile(rf"{SYMPTOMS}(?: (?:cua )?(?:the (?:nay|do)|{PATTERN_GROUP}))?(?: thi sao| la gi)?")),
)
DETAIL_SUFFIX = re.compile(r"\s+(?:la gi|nhu the nao|the nao|ra sao|thi sao)$")
REFERENCE = re.compile(r"^(?:la gi|nao|gi|do dau|nhu the nao|the nao|ra sao|(?:benh|chung|the|truong hop) (?:nay|do))$")
MEDICATION_TOPIC = re.compile(r"^(?:bai )?thuoc (?:dieu tri|chua|tri) (?:cho |cua )?")
FACET_TITLES = {"cause": "Nguyên nhân", "classification": "Thể bệnh", "prevention": "Phòng bệnh", "symptoms": "Triệu chứng"}
TOPIC_LEAD = re.compile(
    r"^(?:bay gio |gio |tiep theo )?(?:(?:toi|minh|em) )?(?:dang |muon )?"
    r"(?:noi ve|tim hieu ve|tra cuu ve|hoi ve|chuyen sang) (?:benh )?"
)
INGREDIENT_USE = re.compile(
    r"^(?:(?:(?:trong|voi|o) )?(?P<topic>.+?),? (?:thi )?)?"
    r"co (?:the |nen )?(?:uong|dung|them) (?P<ingredient>[\w -]+?) (?:duoc )?khong$"
)
INGREDIENT_FORMULA = re.compile(
    r"^(?:trong )?bai thuoc(?: (?:dieu tri|cua))?(?: (?P<topic>.+?))? "
    r"(?:co(?: chua)?|chua) (?P<ingredient>[\w -]+?) khong$"
)
INGREDIENT_FOR_DISEASE = re.compile(
    r"^(?:(?:vi thuoc|duoc lieu|dung) )?(?P<ingredient>.+?) (?:co (?:the )?)?"
    r"(?:(?:duoc )?dung (?:de )?)?(?:chua|tri|dieu tri)"
    r"(?: (?:duoc )?(?P<topic>[^,.?!;]+?))?(?: duoc)? (?:hay )?khong$"
)
INGREDIENT_SCOPE = re.compile(
    r" (?:theo|trong|o|tu) (?:tai lieu|sach|giao trinh|src-\d+|trang(?: pdf| in)? \d+)\b.*?"
    r"(?= (?:hay )?khong$|$)"
)
INGREDIENT_NAME = re.compile(r"^[^\W\d_]+(?:[- ][^\W\d_]+){0,5}$")
INGREDIENT_USES = re.compile(
    r"^(?:(?:cho (?:toi|minh) hoi|xin hoi|vi thuoc|duoc lieu) )?"
    r"(?P<ingredient>[^\W\d_]+(?:[- ][^\W\d_]+){0,11}?) (?:co (?:the )?)?"
    r"(?:(?:duoc )?dung (?:de )?(?:(?:chua|tri|dieu tri|ho tro|cho) )?|(?:chua|tri|dieu tri|ho tro) (?:duoc )?)"
    r"(?:nhung |cac )?(?:benh|chung|the benh) (?:gi|nao)"
    r"(?: (?:theo|trong|o) (?:tai lieu|sach|giao trinh|src-\d+|trang \d+).*)?$"
)
FORMULAS_WITH_INGREDIENT = re.compile(
    r"^(?:liet ke |tim |tat ca )*(?:nhung |cac )?bai thuoc (?:nao )?(?:co(?: chua)?|chua) "
    r"(?P<ingredient>[^\W\d_]+(?:[- ][^\W\d_]+){0,11}?)(?: nao)?$"
)
PERSONAL_INGREDIENT_TOPIC = re.compile(
    r"\b(?:toi|minh|em|tui|tao|be|tre em|ba bau|me bau|phu nu mang thai|nguoi benh|cho con)\b"
)
BARE_TOPIC = re.compile(r"^(?:(?:the |vay )?con )?(?P<topic>[^\W\d_]+(?:[ -][^\W\d_]+){0,9})$")
COMPARE_TAIL = r"(?:nhau)?(?:\s*(?:o (?:diem|cho) nao|nhu the nao|the nao|ra sao|(?:nhung )?diem gi|gi))?"
PAIR_COMPARISON = re.compile(
    rf"^(?P<left>.+?) (?:va|voi|so voi|vs) (?P<right>.+?) "
    rf"(?:co (?:diem nao|gi) )?(?P<mode>giong|khac)(?: {COMPARE_TAIL})?$"
)
DIRECT_COMPARISON = re.compile(
    rf"^(?P<left>.+?) (?P<mode>giong|khac)(?: voi)? (?P<right>.+?)(?: (?:o (?:diem|cho) nao|nhu the nao|ra sao))?$"
)
COMPARE_LEAD = re.compile(r"^(?:so sanh|phan biet) (?:giua )?(?P<left>.+?) (?:va|voi|vs) (?P<right>.+)$")
COMPARE_PREFIX = re.compile(
    r"^(?:(?:nhung|cac) )?(?:diem|su) (?P<mode>giong|khac)(?: nhau| biet)? "
    r"(?:giua|cua) (?P<left>.+?) (?:va|voi|vs) (?P<right>.+?)(?: (?:la gi|nhu the nao))?$"
)


@dataclass(frozen=True)
class SectionQuestion:
    query: str
    kind: str
    topic: str
    follow_up: bool = False
    patterns_requested: bool = False


@dataclass(frozen=True)
class TopicSelection:
    query: str
    heading: str


@dataclass(frozen=True)
class IngredientQuestion:
    topic: str
    ingredient: str

    @property
    def query(self):
        return f"Thuốc điều trị {self.topic}"


@dataclass(frozen=True)
class IngredientUses:
    query: str
    ingredient: str


@dataclass(frozen=True)
class DiseaseComparison:
    query: str
    subjects: tuple[str, str]
    similar: bool


def disease_comparison(question):
    original = " ".join(unicodedata.normalize("NFC", question).split()).rstrip(" ?!.")
    text = fold(original)
    if PERSONAL.search(text) or SOURCE_LABEL.search(text):
        return None
    for qualifier in (DOC_ID, QUERY_PAGE, QUERY_VERSION):
        text = qualifier.sub(lambda match: " " * len(match[0]), text)
    text = BOOK_SUFFIX.sub("", text.rstrip(" ,:"))
    start = LEAD.match(text).end() if LEAD.match(text) else 0
    clause = text[start:]
    match = (COMPARE_PREFIX.fullmatch(clause) or PAIR_COMPARISON.fullmatch(clause)
             or COMPARE_LEAD.fullmatch(clause) or DIRECT_COMPARISON.fullmatch(clause))
    if not match:
        return None
    names = []
    for field in ("left", "right"):
        begin, end = match.span(field)
        raw = original[start + begin:start + end] if len(fold(original)) == len(original) else match[field]
        name = re.sub(r"^(?:bệnh|benh) ", "", raw.strip(), flags=re.I).strip(" “”\"")
        if not 2 <= len(name) <= 100 or re.search(r"[,.?!;]", name):
            return None
        names.append(name)
    return DiseaseComparison(question, (names[0], names[1]), match.groupdict().get("mode") == "giong")


def ingredient_uses(question):
    original = " ".join(unicodedata.normalize("NFC", question).split()).rstrip(" ?!.")
    text = fold(original)
    match = INGREDIENT_USES.fullmatch(text) or FORMULAS_WITH_INGREDIENT.fullmatch(text)
    if (not match or SOURCE_LABEL.search(text) or PERSONAL_INGREDIENT_TOPIC.search(match["ingredient"])
            or match["ingredient"].endswith(" khong")):
        return None
    name = original[slice(*match.span("ingredient"))] if len(original) == len(text) else match["ingredient"]
    return IngredientUses(question, name)


def topic_declaration(question):
    original = " ".join(question.split()).rstrip(" .!")
    match = TOPIC_LEAD.match(fold(original))
    if match:
        subject = original[match.end():].strip(" .–-")
        if (2 <= len(subject) <= 100 and not re.search(r"[;?!,.]", subject)
                and not re.match(r"(?:thuoc|bai thuoc|nguyen nhan|trieu chung|bieu hien|dau hieu|cach)\b", fold(subject))):
            return subject
    return None


def ingredient_question(question):
    original = " ".join(unicodedata.normalize("NFC", question).split()).rstrip(" ?!.")
    text = fold(original)
    if SOURCE_LABEL.search(text):
        return None
    start = LEAD.match(text).end() if LEAD.match(text) else 0
    clause = INGREDIENT_SCOPE.sub("", text[start:])
    match = (INGREDIENT_USE.fullmatch(clause) or INGREDIENT_FORMULA.fullmatch(clause)
             or INGREDIENT_FOR_DISEASE.fullmatch(clause))
    if (not match or not INGREDIENT_NAME.fullmatch(match["ingredient"])
            or match["ingredient"] in {"thuoc", "bai thuoc", "vi thuoc", "gi"}
            or PERSONAL_INGREDIENT_TOPIC.search(match["ingredient"])):
        return None
    begin, end = match.span("ingredient")
    name = original[start + begin:start + end] if len(original) == len(text) else match["ingredient"]
    topic = match["topic"] or ""
    if topic in {"do", "nay", "vua nhac", "the do", "the nay", "benh do", "benh nay"}:
        topic = ""
    elif topic:
        if len(topic.split()) > 16 or re.search(r"[;?!,.]", topic) or PERSONAL_INGREDIENT_TOPIC.search(topic):
            return None
        begin, end = match.span("topic")
        topic = original[start + begin:start + end] if len(original) == len(text) else topic
        topic = re.sub(r"^(?:thể|the|bệnh|benh) ", "", topic, flags=re.I)
    return IngredientQuestion(topic, name)


def section_question(question, *, previous_topic=""):
    original = " ".join(unicodedata.normalize("NFC", question).split()).rstrip(" ?!.")
    text = fold(original)
    if SOURCE_LABEL.search(text) or PERSONAL.search(text):
        return None
    # Keep positions stable so the subject keeps its original spelling.
    for qualifier in (DOC_ID, QUERY_PAGE, QUERY_VERSION):
        text = qualifier.sub(lambda match: " " * len(match[0]), text)
    text = BOOK_SUFFIX.sub("", text.rstrip(" ,:"))
    lead = LEAD.match(text)
    start = lead.end() if lead else 0
    request = text[start:]
    for kind, pattern in BARE:
        if pattern.fullmatch(request):
            anchor_text = fold(previous_topic)
            medication = MEDICATION_TOPIC.match(anchor_text)
            shift = medication.end() if medication else 0
            if not anchor_text or PERSONAL.search(anchor_text[shift:]):
                return SectionQuestion(question, kind, "")
            anchor = previous_topic[shift:].strip(" ?!.")
            return SectionQuestion(
                f"{FACET_TITLES[kind]} của {anchor} ({question.rstrip('?.!')})",
                kind, anchor, follow_up=True,
                patterns_requested=kind == "symptoms" and bool(re.search(r"\bthe\b", request)),
            )
    for kind, pattern in PREFIXES:
        if match := pattern.match(request):
            begin, end = start + match.end(), start + len(DETAIL_SUFFIX.sub("", request))
            break
    else:
        match = next(((kind, match) for kind, pattern in TAILS if (match := pattern.search(request))), None)
        if match is None:
            return None
        kind, tail = match
        begin, end = start, start + tail.start()
    if kind == "symptoms":
        prefix = PATTERN_SUBJECT.match(text[begin:end])
        if prefix:
            begin += prefix.end()
        patterns_requested = prefix is not None or bool(re.search(r"\bthe\b", text[begin:end]))
    else:
        patterns_requested = False
    subject = text[begin:end].strip(" ,:–-\"“”")
    if not 2 <= len(subject) <= 120 or REFERENCE.fullmatch(subject) or re.search(r"[.!?;,]", subject):
        return None
    topic = original[begin:end].strip(" ,:–-\"“”") if len(fold(original)) == len(original) else subject
    return SectionQuestion(question, kind, topic, patterns_requested=patterns_requested)
