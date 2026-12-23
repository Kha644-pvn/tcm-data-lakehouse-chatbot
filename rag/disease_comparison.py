"""Compare explicitly named subjects using separately verified Silver excerpts."""
import re

import psycopg

from rag.answer_output_guard import fold
from rag.section_question import SectionQuestion
from rag.treatment_lookup import answer_facet


SYMPTOM_TERMS = {
    "Sốt": r"sot|phat sot",
    "Sợ lạnh hoặc ớn lạnh": r"so lanh|on lanh|ret run|ghe ret",
    "Đau đầu": r"dau dau|nhuc dau",
    "Chóng mặt": r"chong mat|hoa mat|choang vang",
    "Sổ mũi": r"so mui|chay (?:nuoc )?mui",
    "Ngạt mũi": r"ngat mui|nghet mui|tac mui",
    "Đau họng": r"dau hong|hong (?:kho )?dau|rat hong",
    "Khô họng": r"kho hong|hong kho",
    "Khát": r"khat(?: nuoc)?",
    "Có đờm": r"dom|(?:co|nhieu) dam",
    "Khó thở": r"kho tho|hut hoi",
    "Đau ngực": r"dau nguc|tuc nguc",
    "Mệt mỏi": r"met moi|ue oai",
    "Đau bụng": r"dau bung|bung dau",
    "Buồn nôn": r"buon non|muon non",
    "Nôn": r"(?<!buon )(?<!muon )non(?: mua| oi)?|oi",
    "Tiêu chảy": r"tieu chay|ia chay|(?:di ngoai|dai tien|ia) long",
    "Táo bón": r"tao bon",
    "Ăn kém": r"an (?:uong )?kem|chan an",
    "Mất ngủ": r"mat ngu|kho ngu",
    "Ù tai": r"u tai",
    "Đau lưng": r"dau lung|nhuc lung",
    "Đau khớp": r"dau khop|nhuc khop",
    "Đổ mồ hôi": r"(?:do|ra|co) mo hoi",
}
SYMPTOMS = {
    label: re.compile(rf"\b(?:{terms})\b") for label, terms in SYMPTOM_TERMS.items()
}
NEGATED = re.compile(r"\b(?:khong|chua|chang)(?: (?:he|bi|co|thay|con|cam thay|ra|dau hieu|trieu chung)){0,3}\s*$")
SUBJECT_ALIASES = {"tieu chay": "Ỉa chảy", "ia chay": "Tiêu chảy"}
SYMPTOM_LIST_ITEM = re.compile(
    r"^(?:dau|nhuc|te|sung|do|ngua|noi|chay|mat|giam|tang|yeu|"
    r"cung|run|met|kho|tuc|tim|vang|reo|mach|luoi|phan|nuoc tieu)\s"
)
NON_SYMPTOM_ITEM = re.compile(r"\b(?:khong|chua|chang|benh nhan|nguoi benh|dieu tri|chan doan|neu|"
                              r"nen|can|dung thuoc|do do|vi vay|hoac|va)\b")


def _mentions(text):
    folded = fold(text)
    for label, pattern in SYMPTOMS.items():
        if any(not NEGATED.search(folded[:match.start()]) for match in pattern.finditer(folded)):
            yield label
    # Preserve accents here so words such as “họ” cannot be counted as cough.
    if any(not NEGATED.search(fold(text[:match.start()]) + " ")
           for match in re.finditer(r"\bho\b", text, re.I)):
        yield "Ho"


def _symptom_evidence(excerpts):
    mentions = {}
    for value, _, source in excerpts:
        for label in _mentions(value):
            mentions.setdefault(fold(label), (label, source))
        # Match short, identical list items beyond the synonym vocabulary.
        parts = re.split(r"[,;]", value)
        if len(parts) < 2:
            continue
        for part in parts:
            label = part.strip(" .:–-")
            key = fold(label)
            if (not 2 <= len(key.split()) <= 7 or re.search(r"[.?!:]", label)
                    or not SYMPTOM_LIST_ITEM.match(key) or NON_SYMPTOM_ITEM.search(key)
                    or any(_mentions(label))):
                continue
            mentions.setdefault(key, (label[:1].upper() + label[1:], source))
    return mentions


def compare_diseases(request, **scope):
    try:
        return _compare_diseases(request, **scope)
    except psycopg.Error:
        return {"status": "insufficient_context",
                "answer": "Chưa thể xác minh nguồn để so sánh vì API không truy cập được PostgreSQL."}
    except (OSError, RuntimeError, ValueError):
        return {"status": "insufficient_context",
                "answer": "Chưa thể đọc các mục tài liệu để so sánh. Hãy kiểm tra dữ liệu Silver."}


def _compare_diseases(request, **scope):
    sources = {}

    def cite(source):
        key = (source["document_id"], source["version"], source["passage_id"])
        if key not in sources:
            rank = len(sources) + 1
            sources[key] = {**source, "source_label": f"SOURCE-{rank}", "rank": rank}
        return f"[{sources[key]['source_label']}]"

    def read(subject, kind):
        lookup = SectionQuestion(request.query, kind, subject, patterns_requested=True)
        result = answer_facet(lookup, top_k=10, include_facts=True, **scope)
        if not (result and result.get("facet_facts")) and (alias := SUBJECT_ALIASES.get(fold(subject))):
            lookup = SectionQuestion(request.query, kind, alias, patterns_requested=True)
            result = answer_facet(lookup, top_k=10, include_facts=True, **scope)
        return result.get("facet_facts", ()) if result else ()

    left, right = (subject[:1].upper() + subject[1:] for subject in request.subjects)
    symptoms = [read(subject, "symptoms") for subject in request.subjects]
    if request.similar:
        missing = [subject for subject, excerpts in zip((left, right), symptoms) if not excerpts]
        if missing:
            return {"status": "insufficient_context",
                    "answer": f"Chưa tìm được mục Triệu chứng của **{' và '.join(missing)}** "
                              "trong phạm vi tài liệu đã chọn để đối chiếu."}
        first, second = map(_symptom_evidence, symptoms)
        facts = [
            f"- **{first[key][0]}** · {left} {cite(first[key][1])} · {right} {cite(second[key][1])}"
            for key in sorted(first.keys() & second.keys())
        ]
        if not facts:
            return {"status": "insufficient_context",
                    "answer": f"Chưa xác minh được triệu chứng chung của **{left}** và **{right}** trong các mục đã đọc."}
        heading = f"**Triệu chứng giống nhau giữa {left} và {right}**"
        facts.insert(0, "Mỗi triệu chứng dưới đây được ghi trong mục Triệu chứng của cả hai chủ đề.")
    else:
        heading = f"**Đối chiếu nguyên nhân và triệu chứng của {left} và {right} theo tài liệu YHCT**"
        facts = []
        for subject, excerpts in zip((left, right), symptoms):
            facts.append(f"### {subject}")
            for title, values in (("Nguyên nhân", read(subject, "cause")), ("Triệu chứng", excerpts)):
                facts.append(f"**{title}**")
                if not values:
                    facts.append("Chưa tìm thấy mục tương ứng trong phạm vi tài liệu đã chọn.")
                for value, patterns, source in values:
                    prefix = f"**{' → '.join(patterns)}** · " if patterns else ""
                    facts.append(f"- {prefix}{value} {cite(source)}")
        if not sources:
            return {"status": "insufficient_context", "answer": "Chưa tìm thấy các mục tài liệu cần để so sánh."}
    return {
        "status": "answered", "answer_origin": "chapter_section",
        "answer": "\n\n".join([heading, *facts]),
        "sources": list(sources.values()), "citations": [source["source_label"] for source in sources.values()],
        "result_count": len(sources), "citation_validation": "silver_chapter_section_matched",
        "generation_attempts": 0, "quality": {"passed": True, "ready_for_llm": False, "issues": []},
    }
