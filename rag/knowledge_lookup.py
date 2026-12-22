"""Resolve academic symptom and ingredient relationships with traceable evidence."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import logging
import re
import unicodedata
from typing import Literal

from deltalake import DeltaTable
import psycopg
from psycopg.rows import dict_row

from api.config import SILVER_DELTA_PATH
from api.database import open_connection
from api.routers.sources import build_passage_id
from api.services.manifest_service import load_manifest
from rag.answer_output_guard import fold
from rag.hybrid_service import REAL_DOCS
from rag.section_question import (
    DOC_ID, PERSONAL, PERSONAL_INGREDIENT_TOPIC, QUERY_PAGE, QUERY_VERSION, SOURCE_LABEL,
    IngredientUses, ingredient_uses,
)
from rag.symptom_intake import SYMPTOMS
from rag import treatment_lookup as treatment


LOG = logging.getLogger(__name__)
ACADEMIC_LEAD = re.compile(
    r"^(?:(?:(?:theo|trong|tai) (?:(?:tai lieu|giao trinh|sach)(?: src-\d+)?|src-\d+)"
    r"(?: v\d+(?:\.\d+)+)?|xin hoi|"
    r"cho (?:toi|minh|em) hoi|tra cuu)[:,]? )+"
)
SCOPE_SUFFIX = re.compile(
    r"\s+(?:theo|trong|o|tai) (?:nguon|tai lieu|giao trinh|sach|src-\d+|trang)\b"
)
RELATIONSHIP = re.compile(
    r'^(?:(?P<kind>trieu chung|dau hieu|bieu hien|duoc lieu|vi thuoc) )?'
    r'(?:cum )?["“]?(?P<term>[^"”.,!?;]{1,75}?)["”]? '
    r'(?:thuong )?(?:(?:co )?lien quan (?:den|toi)|(?:xuat hien|gap|duoc mo ta|duoc de cap|duoc nhac toi) (?:trong|o)|'
    r'la (?:mot )?(?:trieu chung|dau hieu) cua) '
    r'(?:nhung |cac )?(?:muc )?(?:benh(?: hoac chung)?|chung|the benh)(?: nao| gi)$'
)
DISEASES_WITH_SYMPTOM = re.compile(
    r'^(?:nhung |cac )?(?:muc )?(?:benh(?: hoac chung)?|chung|the benh) (?:nao|gi) '
    r'(?:thuong )?co (?P<kind>trieu chung|dau hieu|bieu hien(?: lam sang)?) '
    r'(?:cum )?["“]?(?P<term>[^"”.,!?;]{1,75}?)["”]?$'
)
SYMPTOM_START = re.compile(
    rf"^(?:dau|sot|ho|non|met|{'|'.join(SYMPTOMS.values())})(?:\b|$)"
)
NEGATION = re.compile(r"\b(?:khong|chang|chua|het|khong con)\b")


@dataclass(frozen=True)
class RelationshipRequest:
    kind: Literal["symptom", "herb"]
    term: str
    query: str


@dataclass(frozen=True)
class _Scope:
    documents: frozenset[str]
    version: str | None
    manifest_id: str | None
    passage_id: str | None
    pages: frozenset[str]

    def matches(self, edition, location, passage):
        return (
            edition.document_id in self.documents
            and (not self.version or edition.version == self.version)
            and (not self.manifest_id or edition.manifest_id == self.manifest_id)
            and (not self.passage_id or passage.casefold() == self.passage_id.casefold())
            and (not self.pages or location in self.pages)
        )


def relationship_request(question: str) -> RelationshipRequest | None:
    """Recognize a bounded academic relation lookup; leave symptom reports alone."""
    original = " ".join(unicodedata.normalize("NFC", question).split())
    text = fold(original)
    if SOURCE_LABEL.search(text):
        return None
    start = ACADEMIC_LEAD.match(text)
    offset = start.end() if start else 0
    suffix = SCOPE_SUFFIX.search(text, offset)
    clause = text[offset : suffix.start() if suffix else None].strip(" ,.?!:;")
    if PERSONAL.search(clause):
        return None
    ingredient_clause = original[offset : suffix.start() if suffix else None] if len(original) == len(text) else clause
    if uses := ingredient_uses(ingredient_clause):
        return RelationshipRequest("herb", uses.ingredient, question)
    match = RELATIONSHIP.fullmatch(clause) or DISEASES_WITH_SYMPTOM.fullmatch(clause)
    if not match:
        return None
    kind, term = match.group("kind", "term")
    if PERSONAL_INGREDIENT_TOPIC.search(term):
        return None
    if kind in {"duoc lieu", "vi thuoc"}:
        relation_kind = "herb"
    elif kind or SYMPTOM_START.match(term):
        relation_kind = "symptom"
    else:
        return None
    if len(original) == len(text):
        left, right = match.span("term")
        term = original[offset + left : offset + right]
    return RelationshipRequest(relation_kind, term, question)


def _active_editions():
    rows = load_manifest().to_dict("records")
    retired = {row["source_id"] for row in rows if row["status"] == "retired"}
    version_counts = Counter((row["source_id"], row["version"]) for row in rows)
    editions = {}
    for row in rows:
        pair = (row["source_id"], row["version"])
        if pair[0] in retired or version_counts[pair] != 1:
            continue
        key = (*pair, row["manifest_id"])
        editions[key] = treatment.Edition(
            *key, row["file_name"], row["file_hash_sha256"].lower(), row["storage_path"],
        )
    return editions


def _gold_rows(kind, term_key, scope):
    query = """
        SELECT r.kind, r.term_key, r.term, r.disease, r.pattern, r.formula, r.document_id,
               r.version, r.manifest_id, r.passage_id, r.page_or_section, r.excerpt, r.silver_sha256
        FROM yhct_knowledge.verified_relations AS r
        JOIN yhct_gold.document AS document ON document.document_id = r.document_id
        WHERE r.kind = %s
          AND r.term_key = ANY(%s)
          AND r.document_id = ANY(%s)
          AND r.version = COALESCE(%s, document.version)
          AND (%s::text IS NULL OR r.manifest_id = %s)
          AND (%s::text IS NULL OR lower(r.passage_id) = lower(%s))
          AND (%s::text[] IS NULL OR r.page_or_section = ANY(%s))
        ORDER BY r.disease, r.pattern, r.formula, r.document_id, r.page_or_section, r.passage_id
    """
    pages = sorted(scope.pages) or None
    try:
        with open_connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SET LOCAL statement_timeout = '2500ms'")
            accepted_terms = [term_key]
            cursor.execute("SELECT to_regclass('yhct_knowledge.term_alias') IS NOT NULL AS present")
            if cursor.fetchone()["present"]:
                cursor.execute("""
                    SELECT canonical_term_key FROM yhct_knowledge.term_alias
                    WHERE kind = %s AND alias_key = %s AND status = 'verified'
                """, (kind, term_key))
                accepted_terms.extend(row["canonical_term_key"] for row in cursor.fetchall())
            cursor.execute(query, (
                kind, accepted_terms, sorted(scope.documents), scope.version,
                scope.manifest_id, scope.manifest_id, scope.passage_id, scope.passage_id, pages, pages,
            ))
            return cursor.fetchall()
    except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
        LOG.debug("Verified Gold knowledge has not been installed")
    except psycopg.Error:
        LOG.warning("Unable to read verified Gold knowledge", exc_info=True)
    return []


def _silver_pages(rows):
    keys = {(row["document_id"], row["manifest_id"], row["page_or_section"]) for row in rows}
    table = DeltaTable(str(SILVER_DELTA_PATH)).to_pyarrow_table(
        columns=["document_id", "manifest_id", "page_or_section", "file_name", "cleaned_text"],
        filters=[
            ("manifest_id", "in", sorted({key[1] for key in keys})),
            ("page_or_section", "in", sorted({key[2] for key in keys})),
        ],
    )
    pages = {}
    conflicts = set()
    for row in table.to_pylist():
        key = (row["document_id"], row["manifest_id"], row["page_or_section"])
        if key not in keys:
            continue
        value = (row["file_name"], row["cleaned_text"])
        if key in pages and pages[key] != value:
            conflicts.add(key)
        pages[key] = value
    return {key: value for key, value in pages.items() if key not in conflicts}


def _source(edition, location, passage, excerpt, rank):
    return {
        "source_label": f"SOURCE-{rank}", "rank": rank, "score": None,
        "score_type": "section_match", "document_id": edition.document_id, "version": edition.version,
        "manifest_id": edition.manifest_id, "file_name": edition.filename,
        "page_or_section": location, "passage_id": passage, "chunk_text": excerpt,
    }


def _verified_gold(rows, editions, scope):
    if not rows:
        return {}
    pages = _silver_pages(rows)
    findings = {}
    for row in rows:
        loc, passage = row["page_or_section"], row["passage_id"]
        edition = editions.get((row["document_id"], row["version"], row["manifest_id"]))
        if not edition or not scope.matches(edition, loc, passage):
            continue
        filename, text = pages.get((edition.document_id, edition.manifest_id, loc), (None, None))
        excerpt = row["excerpt"]
        if filename != edition.filename or not text or not excerpt or excerpt not in text:
            continue
        if hashlib.sha256(text.encode()).hexdigest() != row["silver_sha256"]:
            continue
        if passage != build_passage_id(manifest_id=edition.manifest_id, page_or_section=loc, cleaned_text=text):
            continue
        _, matches = findings.setdefault(row["term_key"], (row["term"], []))
        matches.append((row["disease"], row["pattern"], row["formula"], edition, loc, passage, excerpt))
    return findings


def _affirmative_mention(text, term_key):
    for clause in re.split(r"[.!?;:\n,]", text):
        folded = treatment.identity(clause)
        match = re.search(rf"(?<!\w){re.escape(term_key)}(?!\w)", folded)
        if match and not NEGATION.search(folded[:match.start()]):
            return True
    return False


def _silver_symptoms(term_key, scope):
    index = treatment.load_index()
    matches = []
    for edition, facet in index.facets:
        location = f"trang {facet.page}"
        passage = index.passages.get((edition, facet.page))
        if (
            facet.kind == "symptoms" and passage and scope.matches(edition, location, passage)
            and _affirmative_mention(facet.text, term_key)
        ):
            pattern = " → ".join(facet.patterns)
            matches.append((facet.disease.capitalize(), pattern, "", edition, location, passage, facet.text))
    registered = treatment.registered_editions({item[3] for item in matches}, scope.version)
    return [item for item in matches if item[3] in registered]


def _render(request, findings, origin):
    sources = {}
    lines = {}
    for disease, pattern, formula, edition, location, passage, excerpt in findings:
        key = (edition, location, passage)
        if key not in sources:
            sources[key] = _source(edition, location, passage, excerpt, len(sources) + 1)
        branch = " → ".join(item for item in (disease, pattern, formula) if item)
        if request.kind == "herb" and not formula:
            branch += " → Mục thuốc"
        lines.setdefault(branch, {})[sources[key]["source_label"]] = None
    source_layer = "Gold PostgreSQL đã duyệt" if origin == "gold_relationship" else "các mục triệu chứng trong Silver"
    intro = (
        f"Tra cứu **{request.term}** trong {source_layer} cho thấy các mục sau trong phạm vi nguồn đã chọn. "
        "Danh sách phản ánh bằng chứng tìm được."
    )
    bullets = [f"- **{branch}** {' '.join(f'[{label}]' for label in labels)}" for branch, labels in lines.items()]
    return {
        "status": "answered", "answer": "\n\n".join((intro, "\n".join(bullets))),
        "answer_origin": origin, "sources": list(sources.values()),
        "citations": [item["source_label"] for item in sources.values()], "result_count": len(sources),
        "citation_validation": "gold_verified_silver_matched" if origin == "gold_relationship" else "silver_symptom_section_matched",
        "generation_attempts": 0, "quality": {"passed": True, "ready_for_llm": False, "issues": []},
    }


def _requested_scope(request, method, editions, document_ids, document_id, version, manifest_id, passage_id):
    query = fold(request.query)
    requested_docs = {item.upper() for item in DOC_ID.findall(query)}
    requested_versions = set(QUERY_VERSION.findall(query))
    if (len(requested_versions) > 1 or (version and requested_versions - {version})
            or re.search(r"\btrang in \d+", query)):
        return None
    documents = {edition.document_id for edition in editions.values()}
    if method == "hybrid":
        documents.intersection_update(REAL_DOCS)
    for selected in (document_ids, [document_id] if document_id else None, requested_docs or None):
        if selected is not None:
            documents.intersection_update(selected)
    if not documents:
        return None
    return _Scope(
        frozenset(documents), version or next(iter(requested_versions), None), manifest_id, passage_id,
        frozenset(f"trang {int(page)}" for page in QUERY_PAGE.findall(query)),
    )


def answer_relationship(
    request, *, method="hybrid", document_ids=None, document_id=None, version=None, manifest_id=None, passage_id=None,
):
    """Read verified Gold first, then check the corresponding Silver sections."""
    unavailable = {"status": "insufficient_context", "answer": "Chưa tìm thấy quan hệ có bằng chứng trong phạm vi nguồn đã chọn."}
    try:
        editions = _active_editions()
    except (OSError, RuntimeError, ValueError):
        LOG.warning("Unable to load source scope for Gold/Silver", exc_info=True)
        return unavailable
    scope = _requested_scope(request, method, editions, document_ids, document_id, version, manifest_id, passage_id)
    if not scope:
        return unavailable
    term_key = treatment.identity(request.term)
    try:
        gold = _verified_gold(_gold_rows(request.kind, term_key, scope), editions, scope)
        if len(gold) > 1:
            options = " hoặc ".join(f"**{name}**" for name, _ in gold.values())
            return {"status": "needs_clarification", "answer": f"Bạn muốn tra thuật ngữ {options}?"}
        if gold:
            _, findings = next(iter(gold.values()))
            return _render(request, findings, "gold_relationship")
    except (OSError, RuntimeError, ValueError):
        LOG.warning("Unable to verify Gold passage against Silver", exc_info=True)
    if request.kind == "herb":
        return treatment.answer_ingredient_uses(
            IngredientUses(request.query, request.term), method=method,
            document_ids=sorted(scope.documents), document_id=document_id, version=scope.version,
            manifest_id=scope.manifest_id, passage_id=scope.passage_id,
        )
    try:
        silver = _silver_symptoms(term_key, scope)
    except (OSError, RuntimeError, ValueError, psycopg.Error):
        LOG.warning("Unable to read Silver symptom sections", exc_info=True)
        return unavailable
    return _render(request, silver, "silver_relationship") if silver else unavailable
