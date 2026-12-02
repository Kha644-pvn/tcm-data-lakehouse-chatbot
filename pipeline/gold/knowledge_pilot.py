"""Seed the review queue for one known Silver passage in yhct_knowledge_test."""
import argparse
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import requests

from api.database import open_connection
from api.routers.sources import build_passage_id

DOCUMENT = "SRC-05"
VERSION = "v1.0"
MANIFEST = "MF-0006"
PASSAGE = "PSG-a9bc906e061a56304dbda777"
PAGE = "trang 443"
PDF_PAGE = 443
EXTRACTOR = "src05_page443_v1"
SCOPE = "ho/ho-noi-thuong/phe-am-hu"
SECTION = "2. Ho do nội thương > 2.1. Phế âm hư"
BLOCK_SECTION = f"{SECTION} > b) Điều trị > Thuốc"

BRANCH = re.compile(r"^2\.[ \t]+Ho do nội thương[ \t]*$", re.MULTILINE)
PATTERN = re.compile(r"^2\.1[.,]?[ \t]+(Ph[éế] âm hư)[ \t]*$", re.MULTILINE)
BOUNDARY = re.compile(r"^2\.2[.,]?[ \t]+", re.MULTILINE)
TREATMENT = re.compile(r"^[ \t]*b\)[ \t]+Điều trị[ \t]*:[ \t]*$", re.MULTILINE)
MEDICATION = re.compile(r"^[ \t]*Thuốc[ \t]*:[ \t]*$", re.MULTILINE)

# Literal name anchors in this version of Silver, checked against the PDF image.
# The pilot stores name-level evidence and leaves amounts and preparation out of the relations.
INGREDIENTS = (
    ("rau-ma", "Rau má", "Rau má"),
    ("vo-re-dau", "Võ rễ dâu", "Vỏ rễ dâu"),
    ("la-chanh", "Lá chanh", "Lá chanh"),
    ("la-tre", "Lá tre", "Lá tre"),
    ("qua-danh-danh", "Quả dành đành", "Quả dành dành"),
    ("cam-thao-day", "Cam thảo dây", "Cam thảo dây"),
)
BLOCK = f"medication_block:{DOCUMENT}/{VERSION}/{MANIFEST}/{PASSAGE}/2.1.b"
COUGH = "disease:ho"
INTERNAL = "pattern:ho-noi-thuong"
LUNG_YIN = "pattern:ho-noi-thuong/phe-am-hu"


@dataclass(frozen=True)
class Entity:
    key: str
    kind: str
    display_name: str


@dataclass(frozen=True)
class Relation:
    subject: str
    predicate: str
    target: str
    start: int
    end: int
    excerpt: str
    section: str
    transcription: str | None = None


@dataclass(frozen=True)
class Pilot:
    entities: tuple[Entity, ...]
    relations: tuple[Relation, ...]
    aliases: tuple[tuple[str, str], ...]


def _one(pattern: re.Pattern, text: str, start: int = 0, end: int | None = None) -> re.Match:
    matches = list(pattern.finditer(text, start, len(text) if end is None else end))
    if len(matches) != 1:
        raise ValueError("Không xác định duy nhất một tiêu đề hoặc vị trong phạm vi pilot.")
    return matches[0]


def extract_pilot(text: str) -> Pilot:
    branch = _one(BRANCH, text)
    boundary = _one(BOUNDARY, text, branch.end())
    pattern = _one(PATTERN, text, branch.end(), boundary.start())
    treatment = _one(TREATMENT, text, pattern.end(), boundary.start())
    medication = _one(MEDICATION, text, treatment.end(), boundary.start())
    entities = [
        Entity(COUGH, "disease", "Ho"),
        Entity(INTERNAL, "pattern", "Ho do nội thương"),
        Entity(LUNG_YIN, "pattern", "Phế âm hư"),
        Entity(BLOCK, "medication_block", "Mục thuốc tại tiểu mục Phế âm hư"),
    ]

    def relation(subject, predicate, target, start, end, section, transcription=None):
        return Relation(subject, predicate, target, start, end, text[start:end], section, transcription)

    pattern_ocr = pattern.group(1)
    relations = [
        relation(COUGH, "has_pattern", INTERNAL, branch.start(), branch.end(), "2. Ho do nội thương"),
        relation(INTERNAL, "has_subpattern", LUNG_YIN, branch.start(), pattern.end(), SECTION,
                 "2. Ho do nội thương\n2.1. Phế âm hư" if pattern_ocr != "Phế âm hư" else None),
        relation(LUNG_YIN, "has_medication_block", BLOCK, treatment.start(), medication.end(), BLOCK_SECTION),
    ]
    aliases = [(LUNG_YIN, pattern_ocr)] if pattern_ocr != "Phế âm hư" else []
    for key, raw, label in INGREDIENTS:
        entity = Entity(f"herb:{key}", "herb", label)
        anchor = _one(re.compile(r"(?<!\w)" + re.escape(raw) + r"(?!\w)"), text, medication.end(), boundary.start())
        entities.append(entity)
        corrected = label if raw != label else None
        relations.append(relation(BLOCK, "has_ingredient", entity.key, anchor.start(), anchor.end(),
                                  BLOCK_SECTION, corrected))
        if corrected:
            aliases.append((entity.key, raw))
    return Pilot(tuple(entities), tuple(relations), tuple(aliases))


def load_source(api_url: str, pdf_path: Path) -> tuple[str, str]:
    parsed = urlsplit(api_url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Pilot yêu cầu API Silver trên máy cục bộ.")
    url = f"{api_url.rstrip('/')}/sources/{DOCUMENT}/traceability/{PASSAGE}"
    with requests.get(url, params={"version": VERSION}, timeout=30, allow_redirects=False) as response:
        response.raise_for_status()
        data = response.json()
    passage = data["passage"]
    observed = (passage["document_id"], passage["version"], passage["manifest_id"],
                passage["passage_id"].lower(), passage["page_or_section"])
    expected = (DOCUMENT, VERSION, MANIFEST, PASSAGE.lower(), PAGE)
    text = passage["cleaned_text"]
    calculated_id = build_passage_id(manifest_id=MANIFEST, page_or_section=PAGE, cleaned_text=text)
    if observed != expected or calculated_id != PASSAGE:
        raise ValueError("Định danh hoặc nội dung passage Silver đã thay đổi.")
    with pdf_path.open("rb") as pdf:
        pdf_hash = hashlib.file_digest(pdf, "sha256").hexdigest()
    if pdf_hash != data["integrity"]["file_hash_sha256"].lower():
        raise ValueError("SHA-256 PDF cục bộ không khớp phiên bản nguồn.")
    return text, pdf_hash


def persist(text: str, pdf_hash: str, pilot: Pilot) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with open_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database()")
        if cur.fetchone()[0] != "yhct_db":
            raise ValueError("Pilot chỉ ghi trong yhct_db.yhct_knowledge_test.")
        cur.execute("SET LOCAL lock_timeout = '5s'")
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"yhct_knowledge_test:{PASSAGE}",))
        cur.execute("""
            SELECT lower(file_hash_sha256) FROM yhct_ops.document_version_history
            WHERE document_id = %s AND version = %s
        """, (DOCUMENT, VERSION))
        if cur.fetchone() != (pdf_hash,):
            raise ValueError("SHA-256 phiên bản trong PostgreSQL không khớp PDF cục bộ.")
        cur.execute("""
            INSERT INTO yhct_knowledge_test.source_passage
                (document_id, version, manifest_id, passage_id, page_label, pdf_page,
                 file_sha256, silver_sha256, silver_length)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (document_id, version, manifest_id, passage_id) DO NOTHING
        """, (DOCUMENT, VERSION, MANIFEST, PASSAGE, PAGE, PDF_PAGE, pdf_hash, digest, len(text)))
        cur.execute("""
            SELECT source_passage_id, page_label, pdf_page, file_sha256, silver_sha256, silver_length
            FROM yhct_knowledge_test.source_passage
            WHERE document_id=%s AND version=%s AND manifest_id=%s AND passage_id=%s
        """, (DOCUMENT, VERSION, MANIFEST, PASSAGE))
        source_id, *stored = cur.fetchone()
        if tuple(stored) != (PAGE, PDF_PAGE, pdf_hash, digest, len(text)):
            raise ValueError("Metadata hoặc nội dung xung đột với passage đã lưu.")
        cur.execute("""
            SELECT candidate_count FROM yhct_knowledge_test.extraction_checkpoint
            WHERE source_passage_id=%s AND silver_sha256=%s AND extractor_version=%s
        """, (source_id, digest, EXTRACTOR))
        checkpoint = cur.fetchone()
        if checkpoint is not None:
            if checkpoint != (len(pilot.relations),):
                raise ValueError("Checkpoint có cùng phiên bản extractor nhưng số ứng viên khác.")
            return "already_loaded"

        ids = {}
        for item in pilot.entities:
            cur.execute("""
                INSERT INTO yhct_knowledge_test.entity (entity_key, kind, display_name)
                VALUES (%s,%s,%s) ON CONFLICT (entity_key) DO NOTHING
            """, (item.key, item.kind, item.display_name))
            cur.execute("""
                SELECT entity_id, kind, display_name FROM yhct_knowledge_test.entity WHERE entity_key=%s
            """, (item.key,))
            entity_id, kind, name = cur.fetchone()
            if (kind, name) != (item.kind, item.display_name):
                raise ValueError("Khóa thực thể xung đột với thực thể đã lưu.")
            ids[item.key] = (entity_id, kind)

        for item in pilot.relations:
            subject_id, subject_kind = ids[item.subject]
            target_id, target_kind = ids[item.target]
            cur.execute("""
                INSERT INTO yhct_knowledge_test.relation
                    (subject_id, subject_kind, predicate, object_id, object_kind, scope_key)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (subject_id, predicate, object_id, scope_key) DO NOTHING
            """, (subject_id, subject_kind, item.predicate, target_id, target_kind, SCOPE))
            cur.execute("""
                SELECT relation_id FROM yhct_knowledge_test.relation
                WHERE subject_id=%s AND predicate=%s AND object_id=%s AND scope_key=%s
            """, (subject_id, item.predicate, target_id, SCOPE))
            relation_id = cur.fetchone()[0]
            cur.execute("""
                INSERT INTO yhct_knowledge_test.relation_evidence
                    (relation_id, source_passage_id, silver_length, offset_start, offset_end,
                     raw_excerpt, pdf_transcription, section_path, extraction_method, extractor_version)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'literal_silver_span',%s)
                ON CONFLICT (relation_id, source_passage_id, offset_start, offset_end) DO NOTHING
            """, (relation_id, source_id, len(text), item.start, item.end, item.excerpt,
                  item.transcription, item.section, EXTRACTOR))

        for entity_key, raw in pilot.aliases:
            cur.execute("""
                INSERT INTO yhct_knowledge_test.entity_alias
                    (entity_id, source_passage_id, alias_text, normalized_key, alias_type)
                VALUES (%s,%s,%s,%s,'ocr_variant')
                ON CONFLICT (entity_id, source_passage_id, alias_type, alias_text) DO NOTHING
            """, (ids[entity_key][0], source_id, raw, " ".join(raw.casefold().split())))
        cur.execute("""
            INSERT INTO yhct_knowledge_test.extraction_checkpoint
                (source_passage_id, silver_sha256, extractor_version, candidate_count)
            VALUES (%s,%s,%s,%s)
        """, (source_id, digest, EXTRACTOR, len(pilot.relations)))
    return "loaded"


def verify_evidence(text: str, pdf_hash: str, pilot: Pilot) -> None:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    expected = {
        (item.subject, item.predicate, item.target, item.start, item.end,
         item.excerpt, item.transcription, item.section)
        for item in pilot.relations
    }
    with open_connection() as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(
            '''SELECT subject.entity_key, r.predicate, target.entity_key, e.offset_start, e.offset_end,
                      e.raw_excerpt, e.pdf_transcription, e.section_path
               FROM yhct_knowledge_test.relation_evidence e
               JOIN yhct_knowledge_test.source_passage p ON p.source_passage_id=e.source_passage_id
               JOIN yhct_knowledge_test.relation r ON r.relation_id=e.relation_id
               JOIN yhct_knowledge_test.entity subject ON subject.entity_id=r.subject_id
               JOIN yhct_knowledge_test.entity target ON target.entity_id=r.object_id
               WHERE p.document_id=%s AND p.version=%s AND p.manifest_id=%s AND p.passage_id=%s
                 AND p.pdf_page=%s AND p.file_sha256=%s AND p.silver_sha256=%s AND r.scope_key=%s''',
            (DOCUMENT, VERSION, MANIFEST, PASSAGE, PDF_PAGE, pdf_hash, digest, SCOPE),
        )
        rows = cur.fetchall()
    if len(rows) != len(expected) or set(rows) != expected:
        raise ValueError("Các đoạn OCR hoặc quan hệ đã lưu không khớp trang nguồn.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--pdf", type=Path, default=Path("bronze/yhct-corpus/SRC_giaotrinh/SRC-05_BG-YHCT-Tap1_2005.pdf"))
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="Write candidate rows into yhct_knowledge_test only.")
    action.add_argument("--verify", action="store_true", help="Compare stored evidence spans with live Silver.")
    args = parser.parse_args()
    text, pdf_hash = load_source(args.api_url, args.pdf)
    pilot = extract_pilot(text)
    if args.verify:
        verify_evidence(text, pdf_hash, pilot)
        state = "evidence_matches"
    elif args.apply:
        state = persist(text, pdf_hash, pilot)
    else:
        state = "validated_only"
    print(f"{state}: {DOCUMENT} {VERSION} {MANIFEST} {PASSAGE}, PDF {PDF_PAGE}; "
          f"{len(pilot.entities)} entities, {len(pilot.relations)} relations/evidence, {len(pilot.aliases)} aliases")


if __name__ == "__main__":
    main()
