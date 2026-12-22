"""Source-scoped medication lookup over the existing Silver snapshot."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
import hashlib
import logging
from pathlib import Path
import re

from deltalake import DeltaTable
import psycopg

from api.config import MANIFEST_PATH, PROJECT_ROOT, SILVER_DELTA_PATH
from api.database import open_connection
from api.routers.sources import build_passage_id
from api.services.manifest_service import load_manifest
from rag.answer_output_guard import fold
from rag.community_chapter_data import MEDICATION_OCR
from rag.community_reference import restore_facet_text
from rag.hybrid_service import REAL_DOCS
from rag.section_question import DOC_ID, FACET_TITLES, QUERY_PAGE, QUERY_VERSION
from rag.treatment_sections import (
    ChapterFacet, MedicationSection, PREVENTION_RECIPE, QUANTITY, medication_rows,
    parse_chapter_facets, parse_sections,
)


logger = logging.getLogger(__name__)
PAGE = re.compile(r"trang (\d+)", re.I)
MEDICATION_REQUEST = re.compile(
    r"\b(?:thuoc (?:dieu tri|chua|tri)|(?:bai thuoc|vi thuoc) (?:cho|chua|tri|dieu tri|gi|nao|cua)|"
    r"ke (?:don|toa)(?: thuoc)?|"
    r"dieu tri bang thuoc|dieu tri\b[^?.!]{1,120}\bbang thuoc|"
    r"(?:uong|dung) thuoc (?:gi|nao)|(?:thuoc|dinh luong|lieu luong) (?:gi|nao|cua))\b"
)
SHORT_REQUEST = re.compile(
    r"(?:(?:the )?con |vay )?(?:(?:bai |vi )?thuoc(?: dieu tri)?|dieu tri bang thuoc|"
    r"dinh luong|lieu luong)(?: (?:cua |cho )?(?:benh|the|truong hop) (?:nay|do))?"
    r"(?: (?:la gi|gi|nao|thi sao|gom nhung gi))?[?.!]*"
)
PATTERN_REQUEST = re.compile(r"(?<!co )\bthe ([\w ]+)")
SUBJECT_PREFIX = re.compile(r"\b(?:(?:bai |vi )?thuoc (?:dieu tri|chua|tri)|bai thuoc cho) (?:cho |cua )?")
SUBJECT_END = re.compile(r"\b(?:the|theo|o|trong|cua|la gi|gi|nao|gom|bang thuoc)\b")
CATEGORY = {"co phuong", "nghiem phuong", "doi phap lap phuong"}
UNAVAILABLE = "Chưa tìm thấy mục thuốc khớp bệnh, thể bệnh và phạm vi nguồn đã chọn. Bạn có thể ghi tên bệnh hoặc thể bệnh như trong tài liệu."


def medication_request(question):
    return bool(MEDICATION_REQUEST.search(fold(question)) or short_request(question))


def short_request(question):
    return bool(SHORT_REQUEST.fullmatch(fold(question)))


def identity(value):
    return " ".join(re.findall(r"\w+", fold(value).replace("ƣ", "u")))


def contains(text, phrase):
    return f" {phrase} " in f" {text} "


@dataclass(frozen=True)
class Edition:
    document_id: str
    version: str
    manifest_id: str
    filename: str
    sha256: str
    path: str = ""


@dataclass(frozen=True)
class TreatmentIndex:
    entries: tuple[tuple[Edition, MedicationSection, tuple[tuple[str, str, str, int], ...], str], ...]
    passages: dict[tuple[Edition, int], str]
    facets: tuple[tuple[Edition, ChapterFacet], ...] = ()


def _silver_passage(edition, page, text):
    return build_passage_id(
        manifest_id=edition.manifest_id, page_or_section=f"trang {page}", cleaned_text=text,
    )


def build_index(rows):
    pages = defaultdict(dict)
    conflicting_pages = defaultdict(set)
    for edition, location, text in rows:
        if (match := PAGE.fullmatch(location)) and text:
            number = int(match[1])
            existing = pages[edition].setdefault(number, text)
            if text != existing:
                conflicting_pages[edition].add(number)
    sections = []
    facets = []
    passages = {}
    for edition, texts in pages.items():
        for page in conflicting_pages[edition]:
            del texts[page]
        ordered = sorted(texts.items())
        reviewed_pages = [
            (page, restore_facet_text(edition.document_id, edition.version, page, _silver_passage(edition, page, text),
                                      text, medication=True) if page in MEDICATION_OCR else text)
            for page, text in ordered
        ]
        used_pages = set()
        for section in parse_sections(reviewed_pages):
            rows = tuple(medication_rows(section.lines))
            formula = section.formula
            # A formula heading can stand alone, but only if it contains a title.
            if formula and (
                QUANTITY.search(formula) or not any(char.isalpha() for char in formula)
                or (not rows and identity(formula) in CATEGORY)
            ):
                formula = ""
            if not (rows or formula):
                continue
            sections.append((edition, section, rows, formula))
            used_pages.update((section.heading_page, *(item[3] for item in rows)))
        for facet in parse_chapter_facets(reviewed_pages):
            facets.append((edition, facet))
            used_pages.add(facet.page)
        for page in used_pages:
            passages[edition, page] = _silver_passage(edition, page, texts[page])
    return TreatmentIndex(tuple(sections), passages, tuple(facets))


@lru_cache(maxsize=2)
def _load_snapshot(delta_version, manifest_mtime):
    editions = [
        Edition(row["source_id"], row["version"], row["manifest_id"], row["file_name"],
                row["file_hash_sha256"].lower(), row["storage_path"])
        for row in load_manifest().to_dict("records")
        if row["status"] != "retired"
    ]
    counts = Counter((edition.document_id, edition.version) for edition in editions)
    by_manifest = {
        (edition.document_id, edition.manifest_id): edition for edition in editions
        if counts[edition.document_id, edition.version] == 1
    }
    table = DeltaTable(str(SILVER_DELTA_PATH), version=delta_version).to_pyarrow_table(
        columns=["document_id", "manifest_id", "file_name", "page_or_section", "cleaned_text"]
    )
    return build_index(
        (edition, row["page_or_section"], row["cleaned_text"])
        for row in table.to_pylist()
        if (edition := by_manifest.get((row["document_id"], row["manifest_id"])))
        and row["file_name"] == edition.filename
    )


def load_index():
    return _load_snapshot(DeltaTable(str(SILVER_DELTA_PATH)).version(), MANIFEST_PATH.stat().st_mtime_ns)


def registered_editions(editions, requested_version):
    if not editions:
        return set()
    with open_connection() as conn, conn.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("""
            SELECT document.document_id, version.version, lower(version.file_hash_sha256)
            FROM yhct_gold.document AS document
            JOIN yhct_ops.document_version_history AS version USING (document_id)
            WHERE document.document_id = ANY(%s)
              AND version.version = COALESCE(%s, document.version)
              AND EXISTS (
                  SELECT 1 FROM yhct_ops.document_processing_log AS log
                  WHERE log.document_id = document.document_id AND log.version = version.version
                    AND log.stage = 'rag_ready'
              )
        """, (sorted({edition.document_id for edition in editions}), requested_version))
        registered = set(cursor.fetchall())
    return {edition for edition in editions if (edition.document_id, edition.version, edition.sha256) in registered}


@lru_cache(maxsize=32)
def _matches_pdf(path: Path, expected_hash, _modified, _size):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == expected_hash


def native_text(edition, page):
    """Return text from the local original only when it matches the registered PDF."""
    try:
        import pymupdf

        root = (PROJECT_ROOT / "bronze").resolve()
        path = (PROJECT_ROOT / edition.path).resolve()
        if not path.is_relative_to(root) or path.name != edition.filename:
            return ""
        stat = path.stat()
        if not _matches_pdf(path, edition.sha256, stat.st_mtime_ns, stat.st_size):
            return ""
        with pymupdf.open(path) as pdf:
            return pdf[page - 1].get_text()
    except (ImportError, OSError, ValueError, RuntimeError, IndexError):
        return ""


def _disease_keys(title):
    plain = identity(re.sub(r"\([^()]+\)", "", title))
    aliases = re.findall(r"\(([^()]+)\)", title)
    terms = {plain, re.sub(r"^(?:benh|chung) ", "", plain), *(identity(alias) for alias in aliases)}
    if plain.startswith("dau "):
        terms.add(re.sub(r"\b(?:cot song|vung|day)\s+", "", plain))
    return {term for term in terms if len(term) >= 2}


def _disease_match(query, term):
    if " " in term:
        return contains(query, term)
    # Single-word titles such as "Ho" must occupy a whole subject position.
    return bool(re.search(
        rf"(?:^|\b(?:dieu tri|chua|tri|cua|benh|chung|cho) ){re.escape(term)}"
        r"(?:$| (?:(?:do|the|o|trong|la|co|bang|dung|uong|src)\b))", query,
    ))


def _short_disease(query, title):
    """Allow a shortened title when its words remain ordered in the document name."""
    start = SUBJECT_PREFIX.search(query)
    if not start:
        return ""
    short = SUBJECT_END.split(query[start.end():], maxsplit=1)[0].strip()
    short = re.sub(r"^(?:benh|chung) ", "", short)
    words = short.split()
    if not 2 <= len(words) <= 9:
        return ""
    plain = re.sub(r"^(?:benh|chung) ", "", identity(re.sub(r"\([^()]+\)", "", title)))
    pattern = r"^" + r"(?: \w+){0,4} ".join(map(re.escape, words)) + r"\b"
    return short if re.search(pattern, plain) else ""


def _pattern_names(pattern, disease):
    label = identity(re.sub(r"\([^()]+\)", "", pattern))
    names = {label, re.sub(r"^(?:do|vi|ve) ", "", label)}
    for name in _disease_keys(disease):
        if label.startswith(name + " "):
            names.add(label[len(name) + 1:])
    return names - {""}


def _pattern_keys(section):
    return set().union(*(_pattern_names(pattern, section.disease) for pattern in section.patterns))


def _path_key(disease, patterns):
    return tuple(min(_pattern_names(name, disease), key=lambda item: (len(item), item), default="")
                 for name in patterns)


def _source_metadata(edition, page, passage, rank):
    return {
        "source_label": f"SOURCE-{rank}", "rank": rank, "score": None, "score_type": "section_match",
        "document_id": edition.document_id, "version": edition.version, "manifest_id": edition.manifest_id,
        "file_name": edition.filename, "page_or_section": f"trang {page}", "passage_id": passage,
    }


FACET_UNAVAILABLE = "Chưa xác minh được mục phù hợp trong phạm vi tài liệu đã chọn."


def _facet_conditions(topic, disease, patterns):
    aliases = _disease_keys(disease)
    bare_disease = re.sub(r"^(?:benh|chung) ", "", topic)
    if topic in aliases or bare_disease in aliases:
        return ()
    for alias in aliases:
        term = re.escape(alias)
        disease_phrase = rf"(?:(?:benh|chung) )?{term}"
        match = re.fullmatch(
            rf"{disease_phrase} (?:the |do )?(.+)|(.+?) (?:(?:do|cua|thuoc|trong) )?{disease_phrase}(?: (?:the |do )?(.+))?",
            topic,
        )
        if match:
            ordered = " the ".join(part for part in (match[1] or match[3], match[2]) if part)
            conditions = tuple(ordered.split(" the "))
            if all(condition in patterns or f"do {condition}" in patterns for condition in conditions):
                return conditions
    return None


def _matching_depth(section, conditions):
    branches = iter(enumerate(section.patterns, 1))
    depth = 0
    for condition in conditions:
        for depth, name in branches:
            if {condition, f"do {condition}"} & _pattern_names(name, section.disease):
                break
        else:
            return None
    return depth


def subject_candidates(subject, *, previous_topic="", document_ids=None):
    """Resolve a named chapter or branch using the same labels as section retrieval."""
    try:
        index = load_index()
    except (OSError, RuntimeError, ValueError, psycopg.Error):
        return ()
    text = identity(subject)
    previous = identity(previous_topic)
    chapters = defaultdict(list)
    for edition, facet in index.facets:
        if document_ids is None or edition.document_id in document_ids:
            chapters[facet.disease].append(facet)
    exact, relative = {}, {}
    for disease, facets in chapters.items():
        chapter_key = min(_disease_keys(disease), key=lambda item: (len(item), item), default=identity(disease))
        names = set().union(*(_pattern_keys(facet) for facet in facets))
        conditions = _facet_conditions(text, disease, names)
        if conditions == ():
            exact.setdefault((chapter_key,), disease.capitalize())
            continue
        if conditions is None and text not in names:
            continue
        for facet in facets:
            depth = _matching_depth(facet, conditions or (text,))
            if depth is None:
                continue
            path = facet.patterns[:depth]
            first, *rest = path
            defined = any(contains(identity(first), alias) for alias in _disease_keys(disease))
            base = first if defined else f"{disease.capitalize()} thể {first}"
            heading = " thể ".join((base, *rest))
            key = (chapter_key, *_path_key(disease, path))
            if conditions is not None:
                exact.setdefault(key, heading)
            else:
                same_chapter = _facet_conditions(previous, disease, names) is not None
                if key not in relative or same_chapter:
                    relative[key] = (heading, same_chapter)
    if exact:
        return tuple(exact.values())
    preferred = [heading for heading, same in relative.values() if same]
    return tuple(preferred or [heading for heading, _ in relative.values()])


def answer_facet(request, *, method, document_ids, document_id, version, manifest_id, passage_id, top_k, include_facts=False):
    text = fold(request.query)
    documents = {item.upper() for item in DOC_ID.findall(text)}
    pages = {int(item) for item in QUERY_PAGE.findall(text)}
    versions = set(QUERY_VERSION.findall(text))
    explicit_scope = documents or pages or versions
    unavailable = {"status": "insufficient_context", "answer": FACET_UNAVAILABLE}
    if (len(pages) > 1 or len(versions) > 1 or re.search(r"\btrang in \d+", text)
            or (version and versions - {version})):
        return unavailable
    version = version or next(iter(versions), None)
    topic = identity(request.topic)
    symptom_lookup = request.kind == "symptoms"
    require_section = bool(explicit_scope or (symptom_lookup and request.patterns_requested))
    try:
        index = load_index()
        branch_names = defaultdict(set)
        for edition, facet in index.facets:
            for pattern in facet.patterns:
                branch_names[edition, facet.disease].update(_pattern_names(pattern, facet.disease))
        grouped = defaultdict(list)
        explicit_diseases = set()
        for edition, facet in index.facets:
            if (
                facet.kind != request.kind
                or (method == "hybrid" and edition.document_id not in REAL_DOCS)
                or (documents and edition.document_id not in documents)
                or (document_ids is not None and edition.document_id not in document_ids)
                or (document_id and edition.document_id != document_id)
                or (version and edition.version != version)
                or (manifest_id and edition.manifest_id != manifest_id)
                or (pages and facet.page not in pages)
                or (passage_id and index.passages[edition, facet.page] != passage_id)
            ):
                continue
            key = (edition, facet.disease)
            conditions = _facet_conditions(topic, facet.disease, branch_names[key])
            if symptom_lookup:
                if conditions is None and topic in branch_names[key]:
                    conditions = (topic,)
                elif conditions is not None:
                    explicit_diseases.add(key)
                if conditions == () and not (request.patterns_requested or explicit_scope):
                    continue
            if conditions is None:
                continue
            if conditions and (symptom_lookup or request.kind == "classification"):
                depth = _matching_depth(facet, conditions)
                if depth is None:
                    continue
                if not symptom_lookup:
                    if depth == len(facet.patterns):
                        continue
                    facet = replace(facet, patterns=facet.patterns[depth:])
            elif conditions and request.kind == "cause":
                relevant = [
                    sentence for sentence in re.split(r"(?<=[.!?])\s+", facet.text)
                    if all(contains(identity(sentence), condition) for condition in conditions)
                ]
                if relevant:
                    facet = replace(facet, text=" ".join(relevant))
                else:
                    facet = replace(facet, text=f"Phần nguyên nhân chung của chương ghi: {facet.text}")
            grouped[key].append(facet)
        current = registered_editions({edition for edition, _ in grouped}, version)
    except (OSError, RuntimeError, ValueError, psycopg.Error):
        logger.exception("Unable to verify textbook sections")
        if include_facts:
            raise
        return unavailable if require_section else None
    candidates = [
        (edition, facets) for (edition, disease), facets in grouped.items()
        if edition in current and (not explicit_diseases or (edition, disease) in explicit_diseases)
    ]
    if not candidates:
        return unavailable if require_section else None
    if symptom_lookup and not explicit_diseases:
        diseases = {identity(facets[0].disease): facets[0].disease.capitalize() for _, facets in candidates}
        if len(diseases) > 1:
            return {"status": "needs_clarification",
                    "answer": f"Bạn muốn xem triệu chứng của thể này trong bệnh nào: {', '.join(diseases.values())}?"}
    edition, facets = max(candidates, key=lambda item: (item[0].document_id == "SRC-05", len(item[1])))
    sources = {}
    facts = []
    excerpts = []
    seen = set()
    last_path = ()
    for facet in facets:
        passage = index.passages[edition, facet.page]
        value = " → ".join(facet.patterns) if facet.patterns and not symptom_lookup else facet.text
        value = restore_facet_text(edition.document_id, edition.version, facet.page, passage, value)
        if request.kind == "prevention":
            value = " ".join(
                sentence for sentence in re.split(r"(?<=[.!?])\s+", value)
                if not PREVENTION_RECIPE.search(fold(sentence)) and not QUANTITY.search(sentence)
            )
        if not value or (value, facet.patterns) in seen:
            continue
        seen.add((value, facet.patterns))
        if facet.page not in sources:
            if len(sources) >= top_k:
                continue
            sources[facet.page] = _source_metadata(
                edition, facet.page, passage, len(sources) + 1,
            )
        if symptom_lookup and facet.patterns != last_path:
            heading = restore_facet_text(edition.document_id, edition.version, facet.page, passage, " → ".join(facet.patterns))
            facts.append(f"**{heading}**")
            last_path = facet.patterns
        elif not symptom_lookup and facet.patterns:
            value = "- " + value
        facts.append(f"{value} [{sources[facet.page]['source_label']}]")
        if include_facts:
            excerpts.append((value, facet.patterns, sources[facet.page]))
    if not facts:
        return unavailable
    if request.kind == "classification":
        visible = {(facet.page, facet.patterns) for facet in facets if facet.page in sources}
        root_patterns = {pattern[0] for _, pattern in visible if pattern}
        facts.insert(0, f"Trong phạm vi các trang được dẫn, tài liệu trình bày {len(root_patterns)} nhóm chính.")
    first = facets[0]
    title = restore_facet_text(
        edition.document_id, edition.version, first.page, index.passages[edition, first.page], first.disease.capitalize()
    )
    return {
        "status": "answered", "answer_origin": "chapter_section",
        "answer": "\n\n".join([f"**{title} — {FACET_TITLES[request.kind]} trong tài liệu**", *facts]),
        "sources": list(sources.values()), "citations": [source["source_label"] for source in sources.values()],
        "result_count": len(sources), "citation_validation": "silver_chapter_section_matched",
        "generation_attempts": 0, "quality": {"passed": True, "ready_for_llm": False, "issues": []},
        **({"facet_facts": excerpts} if include_facts else {}),
    }


def _select(entries, query, facets=(), *, across_patterns=False):
    """Prefer exact disease aliases, then explicitly requested nested patterns."""
    matches = []
    for entry in entries:
        _, section, _, _ = entry
        matched = [key for key in _disease_keys(section.disease) if _disease_match(query, key)]
        if matched:
            matches.append((max(matched, key=len), entry))
    if not matches:
        matches = [
            (short, entry) for entry in entries if (short := _short_disease(query, entry[1].disease))
        ]
        if not matches:
            return [], ()
    disease_keys = {key for key, _ in matches}
    most_specific = {key for key in disease_keys if not any(key != other and contains(other, key) for other in disease_keys)}
    if len(most_specific) > 1:
        examples = tuple(dict.fromkeys(entry[1].disease.capitalize() for key, entry in matches if key in most_specific))
        return [], examples
    matches = [entry for key, entry in matches if key in most_specific]
    patterns = set().union(*(_pattern_keys(section) for _, section, _, _ in matches))
    matched_chapters = {(edition, section.disease) for edition, section, _, _ in matches}
    for edition, facet in facets:
        if (edition, facet.disease) in matched_chapters:
            patterns.update(_pattern_keys(facet))
    explicit = {pattern for pattern in patterns if contains(query, pattern)}
    explicit = {pattern for pattern in explicit if not any(pattern != longer and contains(longer, pattern) for longer in explicit)}
    pattern_query = query
    for key in most_specific:
        pattern_query = re.sub(r"\b" + re.escape(key) + r"\b", " ", pattern_query)
    if (requested := PATTERN_REQUEST.search(pattern_query)) and not any(
        requested[1] == pattern or requested[1].startswith(pattern + " ")
        for pattern in patterns
    ):
        return [], ()
    if explicit:
        matches = [
            entry for entry in matches
            if explicit <= _pattern_keys(entry[1])
        ]
    branches = {
        _path_key(section.disease, section.patterns): section.patterns
        for _, section, _, _ in matches if section.patterns
    }
    if len(branches) > 1 and not across_patterns:
        paths_per_leaf = Counter(path[-1] for path in branches)
        return [], tuple(
            (" → ".join(labels) if paths_per_leaf[path[-1]] > 1 else labels[-1]).capitalize()
            for path, labels in branches.items()
        )
    return matches, ()


def _amount_key(amount, unit):
    return re.sub(r"\b0+(?=\d)", "", amount.replace(" ", "").replace(",", ".").replace("–", "-")), fold(unit)


def _section_amounts(edition, group):
    pages = {p for _, section, rows, _ in group for p in (section.heading_page, *(row[3] for row in rows))}
    # Include the preceding page when a medication heading or table starts there.
    first, last = min(pages), max(pages)
    if last - first > 15:
        return {}
    sections = parse_sections(
        ((page, native_text(edition, page)) for page in range(first, last + 1)),
        initial_disease=group[0][1].disease,
    )
    result = defaultdict(set)
    for section in sections:
        for name, amount, unit, page in medication_rows(section.lines):
            key = (section.heading_page, identity(section.formula), page, identity(name))
            result[key].add(_amount_key(amount, unit))
    return result


def _ingredient_keys(name):
    base = identity(re.sub(r"\([^()]*\)", "", name))
    short = re.sub(r"^(?:la|cu|hat|vo|qua|re|day) ", "", base)
    return {identity(name), base, short} - {""}


def ingredient_membership(ingredient, names, labels, *, complete=False):
    key = identity(ingredient)
    matches = [name for name in names if key in _ingredient_keys(name)]
    evidence = " ".join(f"[{label}]" for label in labels)
    if matches:
        verdict, match = f"**Có trong bài thuốc được dẫn.** Thành phần ghi **{matches[0]}**.", "present"
    elif complete:
        verdict, match = f"**Không có.** Mục thuốc được dẫn không liệt kê **{ingredient}**.", "absent"
    else:
        verdict, match = f"**Chưa thấy {ingredient}** trong các vị đọc được từ mục thuốc được dẫn.", "unverified"
    return f"{verdict} {evidence}\n\nHãy hỏi bác sĩ hoặc dược sĩ trước khi dùng hay thêm một vị thuốc.", match


def answer_ingredient_uses(request, *, method, document_ids, document_id, version, manifest_id, passage_id):
    text = fold(request.query)
    requested_docs = {item.upper() for item in DOC_ID.findall(text)}
    requested_pages = {int(item) for item in QUERY_PAGE.findall(text)}
    versions = set(QUERY_VERSION.findall(text))
    unavailable = {"status": "insufficient_context", "answer": (
        f"Chưa tìm thấy mục thuốc có **{request.ingredient}** trong các thành phần trích được "
        "từ phạm vi tài liệu đã chọn."
    )}
    if len(versions) > 1 or (version and versions - {version}) or re.search(r"\btrang in \d+", text):
        return {"status": "insufficient_context", "answer": "Hãy kiểm tra lại phiên bản và số trang PDF cần tra."}
    version = version or next(iter(versions), None)
    key = identity(request.ingredient)
    try:
        index = load_index()
        matches = []
        for edition, section, rows, formula in index.entries:
            if ((method == "hybrid" and edition.document_id not in REAL_DOCS)
                    or (document_ids is not None and edition.document_id not in document_ids)
                    or (requested_docs and edition.document_id not in requested_docs)
                    or (document_id and edition.document_id != document_id)
                    or (version and edition.version != version)
                    or (manifest_id and edition.manifest_id != manifest_id)):
                continue
            hits = [(name, page) for name, _, _, page in rows
                    if key in _ingredient_keys(name)
                    and (not requested_pages or page in requested_pages)
                    and (not passage_id or index.passages[edition, page].casefold() == passage_id.casefold())]
            if hits:
                matches.append((edition, section, formula, hits))
        current = registered_editions({edition for edition, _, _, _ in matches}, version)
    except (OSError, RuntimeError, ValueError, psycopg.Error):
        logger.exception("Unable to search ingredients in verified treatment sections")
        return {"status": "insufficient_context", "answer": "Chưa đọc được các mục thuốc đã đăng ký để đối chiếu."}

    groups = {}
    sources = {}
    count = 0
    for edition, section, formula, hits in sorted(matches, key=lambda item: (
            identity(item[1].disease), item[0].document_id, item[1].heading_page)):
        if edition not in current:
            continue
        names = ", ".join(dict.fromkeys(name for name, _ in hits))
        pages = dict.fromkeys(page for _, page in hits)
        if not requested_pages and not passage_id:
            pages.setdefault(section.heading_page)
        labels = []
        for page in sorted(pages):
            if (edition, page) not in sources:
                sources[edition, page] = _source_metadata(edition, page, index.passages[edition, page], len(sources) + 1)
            labels.append(f"[{sources[edition, page]['source_label']}]")
        title = restore_facet_text(edition.document_id, edition.version, section.heading_page,
                                   index.passages[edition, section.heading_page], section.disease.capitalize())
        description = " → ".join((*section.patterns, formula or "Mục Thuốc"))
        disease_key = identity(re.sub(r"\([^()]*\)", "", title))
        _, items = groups.setdefault(disease_key, (title, []))
        items.append(f"- **{description}** · Vị ghi trong tài liệu: {names} {' '.join(labels)}")
        count += 1
    if not count:
        return unavailable
    sections = ["\n".join([f"### {title}", "", *items]) for title, items in groups.values()]
    answer = "\n\n".join([
        f"Tìm thấy **{count} mục thuốc** ghi **{request.ingredient}**, thuộc **{len(groups)} bệnh hoặc chứng** "
        "trong phần tài liệu trích xuất được. Đây là các bài thuốc có chứa vị được hỏi.",
        *sections,
        "Danh sách phản ánh thành phần các bài thuốc trong tài liệu. Hiệu quả và cách dùng riêng từng vị cần được đánh giá chuyên môn.",
    ])
    return {
        "status": "answered", "answer": answer, "answer_origin": "ingredient_uses", "formula_count": count,
        "sources": list(sources.values()), "citations": [item["source_label"] for item in sources.values()],
        "result_count": len(sources), "citation_validation": "silver_medication_section_matched",
        "generation_attempts": 0, "quality": {"passed": True, "ready_for_llm": False, "issues": []},
    }


def _render(entries, passages, limit_page, passage_id, *, ingredient=None):
    def in_scope(edition, page):
        return (limit_page is None or page == limit_page) and (not passage_id or passages[edition, page] == passage_id)

    if ingredient:
        key = identity(ingredient)
        matching = [
            entry for entry in entries
            if any(key in _ingredient_keys(name) and in_scope(entry[0], page) for name, _, _, page in entry[2])
        ]
        entries = matching or entries
    grouped = defaultdict(list)
    for entry in entries:
        grouped[entry[0], entry[1].disease, entry[1].patterns].append(entry)
    ordered = sorted(grouped.values(), key=lambda group: (
        group[0][0].document_id in {"SRC-08", "SRC-09"},
        sum(len(entry[2]) for entry in group),
    ), reverse=True)
    sources = {}
    names = []

    def cite(edition, page):
        if (edition, page) not in sources:
            rank = len(sources) + 1
            sources[edition, page] = _source_metadata(edition, page, passages[edition, page], rank)
        return f"[{sources[edition, page]['source_label']}]"

    blocks = []
    for group in ordered if ingredient else ordered[:1]:
        edition, first, _, _ = group[0]
        amounts = {} if ingredient else _section_amounts(edition, group)
        only_names = False
        rows_text = []
        for _, section, rows, formula in group if ingredient else group[:5]:
            visible_rows = [row for row in rows if in_scope(edition, row[3])]
            if not visible_rows and not (formula and in_scope(edition, section.heading_page)):
                continue
            if formula and in_scope(edition, section.heading_page):
                rows_text += [f"**{formula}** {cite(edition, section.heading_page)}", ""]
            for name, amount, unit, page in visible_rows:
                names.append(name)
                key = (section.heading_page, identity(section.formula), page, identity(name))
                verified = amounts.get(key) == {_amount_key(amount, unit)}
                only_names = only_names or not verified
                value = f"{name} — {amount} {unit}" if verified else name
                rows_text.append(f"- {value} {cite(edition, page)}")
            rows_text.append("")
        if not rows_text:
            continue
        title = " → ".join((first.disease.capitalize(), *first.patterns))
        title = restore_facet_text(edition.document_id, edition.version, first.heading_page,
                                   passages[edition, first.heading_page], title)
        if only_names and not ingredient:
            rows_text.append("Các vị thiếu định lượng cần được đối chiếu với PDF gốc.")
        if len(group) > 5 and not ingredient:
            rows_text.append("Xem mục Điều trị trong tài liệu để tra các phương còn lại.")
        blocks.append("\n".join([f"**{title} → Điều trị → Thuốc**", "", *rows_text]).strip())
    if not sources:
        return {"status": "insufficient_context", "answer": UNAVAILABLE}
    answer = "\n\n".join(blocks)
    membership = {}
    if ingredient:
        if not names:
            return {"status": "insufficient_context", "answer": UNAVAILABLE}
        status, match = ingredient_membership(ingredient, names, [source["source_label"] for source in sources.values()])
        answer = f"{status}\n\n{answer}"
        membership["ingredient_match"] = match
    return {
        "status": "answered", "answer": answer, **membership,
        "sources": list(sources.values()), "citations": [source["source_label"] for source in sources.values()],
        "result_count": len(sources), "answer_origin": "treatment_section",
        "citation_validation": "silver_medication_section_matched", "generation_attempts": 0,
        "quality": {"passed": True, "ready_for_llm": False, "issues": []},
    }


def answer_medication(query, *, original_query, method, document_ids, document_id, version, manifest_id, passage_id, ingredient=None):
    scope_text = fold(original_query)
    contextual_scope = fold(query)
    requested_docs = {item.upper() for item in (DOC_ID.findall(scope_text) or DOC_ID.findall(contextual_scope))}
    requested_pages = {int(item) for item in (QUERY_PAGE.findall(scope_text) or QUERY_PAGE.findall(contextual_scope))}
    requested_versions = set(QUERY_VERSION.findall(scope_text) or QUERY_VERSION.findall(contextual_scope))
    if re.search(r"\btrang in \d+", contextual_scope):
        return {"status": "insufficient_context", "answer": "Vui lòng ghi số trang PDF ghi trong trích dẫn để xác định đúng trang."}
    if len(requested_pages) > 1 or len(requested_versions) > 1 or (version and requested_versions - {version}):
        return {"status": "insufficient_context", "answer": UNAVAILABLE}
    page = next(iter(requested_pages), None)
    version = version or next(iter(requested_versions), None)
    try:
        index = load_index()
        scoped = [
            entry for entry in index.entries
            if (not requested_docs or entry[0].document_id in requested_docs)
            and (method != "hybrid" or entry[0].document_id in REAL_DOCS)
            and (document_ids is None or entry[0].document_id in document_ids)
            and (not document_id or entry[0].document_id == document_id)
            and (not version or entry[0].version == version)
            and (not manifest_id or entry[0].manifest_id == manifest_id)
            and any(
                (page is None or candidate == page)
                and (not passage_id or index.passages[entry[0], candidate] == passage_id)
                for candidate in {entry[1].heading_page, *(row[3] for row in entry[2])}
            )
        ]
        # The matcher sees bare disease/thể text, not source names or page qualifiers.
        lookup = identity(QUERY_PAGE.sub("", QUERY_VERSION.sub("", DOC_ID.sub("", fold(query)))))
        current = registered_editions({entry[0] for entry in scoped}, version)
        entries, choices = _select(
            [entry for entry in scoped if entry[0] in current], lookup, index.facets,
            across_patterns=bool(ingredient),
        )
    except (OSError, ValueError, RuntimeError, psycopg.Error):
        logger.exception("Unable to read the treatment sections or verify their editions")
        return {"status": "insufficient_context", "answer": UNAVAILABLE}
    if choices:
        values = ", ".join(choices[:8])
        return {
            "status": "needs_clarification", "answer_origin": "treatment_section",
            "treatment_choices": list(choices[:8]),
            "answer": f"Tài liệu có các mục điều trị riêng cho {values}. Bạn muốn tra mục nào?",
        }
    if entries:
        return _render(entries, index.passages, page, passage_id, ingredient=ingredient)
    return {"status": "insufficient_context", "answer": UNAVAILABLE}
