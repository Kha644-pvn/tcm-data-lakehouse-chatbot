"""Recover disease, pattern and medication blocks from ordered Silver pages."""
from dataclasses import dataclass
import re

from rag.answer_output_guard import fold as fold_accents


NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)(?:[.,)]\s*|\s+)(.+)$")
CHAPTER_START = re.compile(r"^(?:bai|chuong)\s+\d+[.:]\s+")
INTRO = re.compile(r"^[‘'\". ]*(?:i+|1|j)?[.,) ]*\s*(?:dai cuong|dinh nghia)\b")
PATTERN_FACET = re.compile(r"^(?:trieu chung|bieu hien(?: lam sang)?|chan doan|phap|phuong|dieu tri)(?:[ :.]|$)")
SYMPTOM_HEADING = re.compile(r"^(?:trieu chung|bieu hien)(?: lam sang)?(?:\s*[:.]|$)")
GROUP_HEADING = re.compile(r"^(?:co phuong|nghiem phuong|doi phap lap phuong|bai thuoc|phuong thuoc|bai)\b")
ALTERNATIVE_FORMULA = re.compile(r"^hoac (?:dung|chon) ")
TOPIC_BOUNDARY = re.compile(
    r"^(?:chan d[o0]an va dieu tri|dieu tri theo y hoc|cac the lam sang|the benh|y hoc chung cu|"
    r"cau hoi|tu luong gia|luong gia|muc tieu|dai cuong|dinh nghia|nguyen nhan|"
    r"phong benh|goi y lien he|tai lieu tham khao)\b"
)
DRUG_START = re.compile(
    r"^(?:dieu tri bang (?:phuong phap )?(?:dung )?thuoc|dung thuoc|thuoc(?: uong(?: trong)?)?|thuac)"
    r"(?:\s*[:.]|$)"
)
TREATMENT_START = re.compile(r"^(?:dieu tri|phuong)\s*[:.]?$")
DRUG_END = re.compile(
    r"^(?:cham cuu|cham|xoa bop|thuy cham|phong benh|goi y lien he|tai lieu tham khao|"
    r"chua benh khong dung thuoc|dieu tri (?:bang phuong phap )?khong dung thuoc|khong dung thuoc|"
    r"thuoc dung ngoai|thuoc xong)\b"
)
INSTRUCTIONS = re.compile(
    r"^(?:do (?=\d|nuoc\b)|sac|uong|dun|tan nho|tan bot|sao (?:tan|vang|den|chin)|cho vao|them nuoc|"
    r"cach (?:lam|dung|sac|bao che)|moi ngay|lieu dung|neu|chu y|luu y|nguoi lon|tre em|"
    r"phuong nay|dung khi|co the|gia them|cac vi|cac thuoc|cho uong|hoac (?:dung|chon))\b"
)
AMOUNT = r"\d{1,4}(?:[.,]\d+)?(?:\s*[-–]\s*\d{1,4}(?:[.,]\d+)?)?"
UNIT = r"mg|mcg|µg|μg|ml|g|gam|gram|lát|củ|quả|lá|nhánh|cặp"
QUANTITY = re.compile(rf"(?<![\w/])(?P<amount>{AMOUNT})\s*(?P<unit>{UNIT})(?!\w)", re.I)
NAME = re.compile(r"[^\W\d_][^\W\d_ ()’'.,/-]{0,60}(?:[ ()’'.,/-]+[^\W\d_]+)*[ )]*", re.UNICODE)
WATERMARK = re.compile(r"^\w+(?:[._]\w+)+.*\d{1,2}/\d{1,2}/\d{4}", re.UNICODE)


def fold(value):
    return fold_accents(value).replace("ƣ", "u")


def medication_rows(lines):
    """Read alternating name/amount lines and rows containing several pairs."""
    pending = None
    for line, location in lines:
        line = line.strip("-–• :\t")
        if not line or line.isdecimal() or WATERMARK.match(line):
            continue
        if INSTRUCTIONS.match(fold(line)):
            pending = None
            continue
        matches = list(QUANTITY.finditer(line))
        cursor = 0
        for match in matches:
            item = line[cursor:match.start()].strip(" ,;:|-–}")
            if INSTRUCTIONS.match(fold(line[cursor:].lstrip(" ,;:|-–}"))):
                pending = None
                break
            name, name_location = pending if not item and pending else (item, location)
            if name_location == location and NAME.fullmatch(name) and len(name.split()) <= 9:
                yield name, match["amount"], match["unit"], location
            cursor = match.end()
            pending = None
        else:
            remainder = line[cursor:].strip(" ,;:|-–}")
            pending = (remainder, location) if (
                not INSTRUCTIONS.match(fold(remainder)) and NAME.fullmatch(remainder) and len(remainder.split()) <= 9
            ) else None


@dataclass(frozen=True)
class MedicationSection:
    disease: str
    patterns: tuple[str, ...]
    formula: str
    heading_page: int
    lines: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class ChapterFacet:
    disease: str
    kind: str
    page: int
    text: str
    patterns: tuple[str, ...] = ()


MAJOR_PREFIX = re.compile(
    r"^[ivxl|]+\s*[.,:)]\s*|^[ivxl|1]+\s*[.,:)]?\s+(?="
    r"(?:dinh nghia|dai cuong|nguyen nhan|trieu chung|bieu hien|lam sang|the benh|cac the|phan loai|"
    r"phong (?:benh|ngua|tranh)|goi y|tai lieu)\b)"
)
CLASSIFICATION = re.compile(r"^(?:the benh|cac the (?:benh|lam sang)|phan loai)\b")
CAUSE_HEADING = re.compile(
    r"^(?:dinh nghia va )?nguyen nhan(?:(?: va|,) (?:co che(?: benh sinh)?|benh sinh))?"
    r"(?: theo (?:y hoc (?:co truyen|hien dai)|yhct|yhhd))?(?:\s*[:.]|$)"
    r"|^dinh nghia va nguyen nhan\b"
)
CLINICAL_HEADING = re.compile(r"^lam sang\s*[:.]?$")
CLINICAL_END = re.compile(r"^(?:can lam sang|chan doan|bien chung|tien trien|dieu tri|phong benh)\b")
PREVENTION_HEADING = re.compile(r"^(?:phong benh|phong ngua|du phong|phong tranh)(?:\s*[:.]|$)")
PREVENTION_RECIPE = re.compile(r"\b(?:ruou|uong|sac lay|dung thuoc|ngam|giot|(?:nho|gio) mui|nuoc toi|nhung bai thuoc)\b")


def _mostly_uppercase(title):
    letters = [char for char in title if char.isalpha()]
    return bool(letters) and sum(char.isupper() for char in letters) / len(letters) >= 0.8


def _heading(line, following, in_treatment, *, facet_titles=False):
    """Return chapter title when adjacent structural headings identify it."""
    if re.search(r"\.{3,}|_{3,}", line):
        return None
    token = CHAPTER_START.match(fold(line))
    if token and fold(line).startswith("bai "):
        title = re.sub(r"^\S+\s+\d+[.:]\s+", "", line)
        introduction = fold(following[0]) if following else ""
        if not in_treatment and (title.isupper() or introduction == "muc tieu"
                                 or (facet_titles and INTRO.match(introduction))):
            return title, 0
        return None
    parts = NUMBERED.fullmatch(line)
    title = parts[2] if parts else line
    if not _mostly_uppercase(title) or len(title) > 140 or title.startswith("("):
        return None
    parts = [title]
    for offset, next_line in enumerate(following):
        if INTRO.match(fold(next_line)):
            return " ".join(parts), offset
        if facet_titles and not (MAJOR_PREFIX.match(fold(line)) or TOPIC_BOUNDARY.match(fold(title))
                                 or SYMPTOM_HEADING.match(fold(title)) or CLINICAL_END.match(fold(title))):
            next_heading = MAJOR_PREFIX.sub("", fold(_body(next_line)))
            if CAUSE_HEADING.match(next_heading) or SYMPTOM_HEADING.match(next_heading):
                return " ".join(parts), offset
        if not next_line.isupper() or len(next_line) > 120 or not (
            next_line.startswith("(") or fold(next_line).startswith(("va ", "hoac "))
        ):
            return None
        parts.append(next_line)
    return None


def _body(line):
    line = re.sub(r"^[^a-z0-9À-ỹ(]+", "", line, flags=re.I)
    numeric = NUMBERED.fullmatch(line)
    if numeric:
        return numeric[2]
    if (unpunctuated := re.fullmatch(r"[^\W\d_]\s+(.+)", line)) and PATTERN_FACET.match(fold(unpunctuated[1])):
        return unpunctuated[1]
    return re.sub(r"^\(?[^\W\d_]\s*[.)]\s*", "", line)


def _pattern(body, following, level, *, allow_single=False):
    title = body.partition(":")[0].strip()
    normalized = fold(title)
    if normalized.startswith("the ") and not PATTERN_FACET.match(normalized[4:]):
        return title[4:]
    facet = fold(_body(following[0])) if following else ""
    if (PATTERN_FACET.match(facet) or DRUG_START.match(facet)) and (
        " " in normalized or allow_single or SYMPTOM_HEADING.match(facet)
    ) and 2 <= len(normalized) and len(title.split()) <= 16:
        return title
    child = NUMBERED.match(following[0]) if following else None
    if child and child[1].count(".") >= level and " " in normalized and len(title.split()) <= 12:
        return title
    return None


def _page_lines(pages):
    """Preview the next page only if it belongs to the same continuous range."""
    previous = None
    for page, text in pages:
        lines = [
            line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().isdecimal() and not WATERMARK.match(line.strip())
        ]
        if previous:
            yield *previous, lines[:3] if page == previous[0] + 1 else []
        previous = (page, lines)
    if previous:
        yield *previous, []


def parse_chapter_facets(pages):
    """Read explicit chapter sections, preserving the path of each symptom block."""
    disease = kind = ""
    patterns = {}
    reading_symptoms = False
    prior = None

    def content_facet(page, lines):
        if reading_symptoms:
            return ChapterFacet(disease, "symptoms", page, " ".join(lines), tuple(patterns.values()))
        return ChapterFacet(disease, kind, page, " ".join(lines))

    for page, lines, preview in _page_lines(pages):
        if prior is not None and page != prior + 1:
            disease = kind = ""
            patterns.clear()
            reading_symptoms = False
        prior = page
        pending = []
        skip_title_until = -1
        for index, line in enumerate(lines):
            if index <= skip_title_until:
                continue
            following = lines[index + 1:index + 4]
            chapter = _heading(line, following, False, facet_titles=True)
            folded = fold(line)
            major = MAJOR_PREFIX.match(folded)
            body = _body(line)
            key = fold(body)
            heading = MAJOR_PREFIX.sub("", key)
            prevention = PREVENTION_HEADING.match(heading)
            cause = CAUSE_HEADING.match(heading)
            classification = CLASSIFICATION.match(heading)
            symptoms = (major or kind != "classification") and (
                SYMPTOM_HEADING.match(heading) or CLINICAL_HEADING.match(heading)
            )
            ends_clinical = kind == "symptoms" and (CLINICAL_END.match(heading) or DRUG_START.match(key))
            if chapter or major or prevention or cause or classification or symptoms or ends_clinical:
                if pending and disease:
                    yield content_facet(page, pending)
                pending = []
                patterns.clear()
                reading_symptoms = False
                if chapter:
                    disease, components = chapter
                    skip_title_until = index + components
                    kind = ""
                else:
                    kind = ("prevention" if prevention else "cause" if cause else
                            "classification" if classification else "symptoms" if symptoms else "")
                    reading_symptoms = kind == "symptoms"
                    if kind in {"prevention", "cause", "symptoms"} and ":" in line:
                        if inline := line.split(":", 1)[1].strip():
                            pending.append(inline)
                continue
            if not disease:
                continue
            if kind == "classification":
                numbered = NUMBERED.fullmatch(line.lstrip("–_*• -"))
                pattern = None
                if numbered and not (PATTERN_FACET.match(key) or DRUG_END.match(key) or TOPIC_BOUNDARY.match(key)):
                    level = numbered[1].count(".") + 1
                    pattern = _pattern(body, (following + preview)[:3], level, allow_single=True)
                    if not pattern and "khong thanh mot the rieng" in fold(" ".join(following)):
                        yield ChapterFacet(disease, kind, page, f"Tài liệu nêu thêm trường hợp “{body}” và ghi trường hợp này không thành một thể riêng.")
                symptom_heading = SYMPTOM_HEADING.match(key)
                if pattern or symptom_heading or PATTERN_FACET.match(key) or DRUG_START.match(key) or DRUG_END.match(key):
                    if pending:
                        yield content_facet(page, pending)
                    pending = []
                    reading_symptoms = bool(symptom_heading and patterns)
                    if pattern:
                        patterns = {depth: label for depth, label in patterns.items() if depth < level}
                        patterns[level] = pattern
                        yield ChapterFacet(disease, kind, page, pattern, tuple(patterns.values()))
                    elif reading_symptoms and (inline := re.split(r"[:.]", body, maxsplit=1)[-1].strip()) != body:
                        if inline:
                            pending.append(inline)
                elif reading_symptoms:
                    pending.append(line)
            elif kind in {"prevention", "cause", "symptoms"}:
                if TREATMENT_START.fullmatch(key) or DRUG_START.match(key):
                    if pending:
                        yield ChapterFacet(disease, kind, page, " ".join(pending))
                    kind, pending = "", []
                else:
                    pending.append(line)
        if pending and disease:
            yield content_facet(page, pending)


def parse_sections(pages, *, initial_disease=""):
    """Yield formula blocks. Never carry disease or formula over a missing page."""
    disease = initial_disease
    patterns: dict[int, str] = {}
    active = False
    in_treatment = False
    formula = ""
    heading_page = 0
    content = []
    prior = None

    def completed():
        if active and disease and (content or formula):
            return MedicationSection(disease, tuple(patterns.values()), formula, heading_page, tuple(content))

    for page, lines, preview in _page_lines(pages):
        if prior is not None and page != prior + 1:
            if section := completed():
                yield section
            disease, patterns, active, content, formula = "", {}, False, [], ""
            in_treatment = False
        prior = page
        skip_title_until = -1
        for index, line in enumerate(lines):
            if index <= skip_title_until:
                continue
            following = lines[index + 1:index + 4]
            chapter = _heading(line, following, in_treatment)
            body = _body(line)
            key = fold(body)
            numbered = NUMBERED.fullmatch(re.sub(r"^[–_*• -]+", "", line))
            pattern = None
            level = 0
            if numbered:
                level = numbered[1].count(".") + 1
                if not chapter and not (PATTERN_FACET.match(key) or DRUG_END.match(key) or TOPIC_BOUNDARY.match(key)):
                    pattern = _pattern(body, (following + preview)[:3], level)
            boundary = bool(
                re.match(r"^[IVXL]+\s*[.,:]?\s+", line) or INTRO.match(fold(line))
                or (numbered and level <= 1 and TOPIC_BOUNDARY.match(key))
            )
            start = DRUG_START.match(key)
            treatment_start = TREATMENT_START.fullmatch(key)
            group = GROUP_HEADING.match(key) if in_treatment else None
            alternate = ALTERNATIVE_FORMULA.match(key) if in_treatment else None
            alternate_body = body[alternate.end():].strip() if alternate else ""
            inline_alternate = alternate and any(medication_rows(((alternate_body, page),)))
            if alternate or (group and group[0] == "bai"):
                table_follows = any(medication_rows((item, page) for item in following))
                if not inline_alternate and not table_follows and not line.startswith(("+", "-", "*", "•")) and not key.endswith(":"):
                    alternate, group = None, None
            stop = bool(DRUG_END.match(key) or (active and PATTERN_FACET.match(key) and not start))
            if chapter or pattern or boundary or start or treatment_start or group or alternate or stop:
                if section := completed():
                    yield section
                content, formula, active = [], "", False
            if chapter:
                disease, components = chapter
                skip_title_until = index + components
                patterns, in_treatment = {}, False
            elif pattern:
                patterns = {depth: label for depth, label in patterns.items() if depth < level}
                patterns[level] = pattern
                in_treatment = False
            elif boundary:
                patterns, in_treatment = {}, False
            elif treatment_start:
                in_treatment = True
            elif start or group or alternate:
                in_treatment = True
                active, heading_page = True, page
                if inline_alternate:
                    formula = "Phương án khác"
                    content.append((alternate_body, page))
                elif alternate:
                    formula = alternate_body.rstrip(":")
                elif group:
                    if ":" in body and fold(body.split(":", 1)[0]) in {"co phuong", "nghiem phuong", "bai thuoc", "phuong thuoc"}:
                        formula = body.split(":", 1)[1].strip().strip(":")
                    else:
                        formula = body.rstrip(":")
                    if not formula and group[0] in {"co phuong", "nghiem phuong", "doi phap lap phuong"}:
                        formula = body.split(":", 1)[0].strip()
                    if group[0] == "doi phap lap phuong":
                        formula = "Đối pháp lập phương"
                    if len(formula) > 150 or INSTRUCTIONS.match(fold(formula)):
                        formula = ""
                elif ":" in body:
                    rest = body.split(":", 1)[1].strip()
                    if rest:
                        content.append((rest, page))
            elif stop:
                in_treatment = False
            elif active:
                content.append((line, page))
    if section := completed():
        yield section
