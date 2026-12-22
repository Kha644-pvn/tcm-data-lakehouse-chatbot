"""Extract source-scoped Gold candidates from a pinned Silver snapshot."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from deltalake import DeltaTable

from api.config import SILVER_DELTA_PATH
from api.database import open_connection
from api.services.manifest_service import load_manifest
from api.services.minio_service import cleanup_temp_file, download_to_temp
from rag.symptom_intake import SYMPTOMS
from rag.treatment_lookup import (
    Edition, PAGE, TreatmentIndex, _silver_passage, build_index, contains, identity,
    registered_editions,
)

ACTIVE_DOCUMENTS = frozenset({"SRC-03", "SRC-05", "SRC-06", "SRC-07", "SRC-08", "SRC-09"})
SYMPTOM_TERMS = (*SYMPTOMS, "đau dữ gấp")
# Phrases used in the clinical sections of SRC-05. Matches are still candidates.
SRC05_SYMPTOM_TERMS = (
    "ho khan", "ho đờm nhiều", "họng khô đau", "đại tiện lỏng", "mót rặn",
    "thích chườm nóng", "mạch trầm", "đau nhất định một chỗ", "dưới bụng có cục cứng",
    "đại tiện sắc đen", "ợ chua", "ợ hơi", "váng đầu", "ù tai", "trí nhớ giảm sút",
    "chân tay rũ mỏi", "ăn uống kém", "miệng khát", "mất tiếng", "nấc",
    "bụng đầy tức", "nôn ra nước trong", "phân sống", "hậu môn nóng", "chân tay lạnh",
    "nước đái ít", "phù nề", "tiểu tiện vàng", "rêu lưỡi vàng nhầy", "đại tiện khó",
    "lưng gối yếu sức", "đau nhức các khớp", "đau nhức dữ dội", "đau liên tục",
    "gò má đỏ", "ghê rét", "sợ lạnh", "ngạt mũi", "chảy nước mũi", "khô họng",
    "không có mồ hôi", "đau giật từng cơn", "rêu lưỡi trắng mỏng",
)
EXTRACTOR_REVISION = "2"


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Candidate:
    edition: Edition
    page: int
    passage_id: str
    silver_sha256: str
    kind: str
    term_key: str
    term: str
    disease: str
    pattern: str
    formula: str
    heading_page: int | None
    excerpt: str
    start: int
    end: int

    @property
    def key(self):
        values = (
            self.edition.document_id, self.edition.version, self.edition.manifest_id,
            self.passage_id, self.silver_sha256, self.kind, self.term_key, self.disease,
            self.pattern, self.formula, self.heading_page, self.start, self.end,
        )
        return _sha256(json.dumps(values, ensure_ascii=False))


def _excerpt(raw_text, term_key, permitted_text):
    hits = []
    for line in re.finditer(r"[^\r\n]+", raw_text):
        text = line.group().strip()
        normalized = identity(text)
        if normalized and contains(normalized, term_key) and contains(permitted_text, normalized):
            start = line.start() + len(line.group()) - len(line.group().lstrip())
            hits.append((text, start, start + len(text)))
    return hits[0] if len(hits) == 1 else None


def extract_candidates(index: TreatmentIndex, pages: dict[tuple[Edition, int], str]):
    candidates = {}

    def add(edition, page, kind, term, disease, patterns, formula, heading_page, section_text):
        text = pages.get((edition, page))
        passage = index.passages.get((edition, page))
        key = identity(term)
        if not (key and disease.strip() and text and passage):
            return
        if _silver_passage(edition, page, text) != passage:
            return
        found = _excerpt(text, key, identity(section_text))
        if found:
            candidate = Candidate(
                edition, page, passage, _sha256(text), kind, key, term, disease,
                " → ".join(patterns), formula, heading_page, *found,
            )
            candidates[candidate.key] = candidate

    for edition, section, ingredients, formula in index.entries:
        for herb, _, _, page in ingredients:
            section_text = "\n".join(line for line, line_page in section.lines if line_page == page)
            add(edition, page, "herb", herb, section.disease, section.patterns, formula,
                section.heading_page, section_text)

    for edition, facet in index.facets:
        if facet.kind == "symptoms":
            facet_text = identity(facet.text)
            terms = (*SYMPTOM_TERMS, *SRC05_SYMPTOM_TERMS) if edition.document_id == "SRC-05" else SYMPTOM_TERMS
            for term in terms:
                if contains(facet_text, identity(term)):
                    add(edition, facet.page, "symptom", term, facet.disease, facet.patterns, "", None, facet.text)

    return list(candidates.values())


def load_snapshot(*, silver_version=None, document_ids=ACTIVE_DOCUMENTS):
    document_ids = frozenset(document_ids)
    if not document_ids or not document_ids <= ACTIVE_DOCUMENTS:
        raise ValueError("Phải chọn nguồn thuộc tập YHCT hiện hành.")
    table = DeltaTable(str(SILVER_DELTA_PATH), version=silver_version)
    manifest = [
        Edition(row["source_id"], row["version"], row["manifest_id"], row["file_name"],
                row["file_hash_sha256"].lower(), row["storage_path"])
        for row in load_manifest().to_dict("records")
        if row["source_id"] in document_ids and row["status"] != "retired"
    ]
    editions = registered_editions(manifest, None)
    counts = Counter(edition.document_id for edition in editions)
    if counts != Counter(dict.fromkeys(document_ids, 1)):
        raise ValueError(f"Cần đúng một phiên bản rag_ready cho mỗi nguồn đã chọn, hiện có {sorted(counts.items())}.")
    by_manifest = {(edition.document_id, edition.manifest_id): edition for edition in editions}
    rows = []
    pages = {}
    for row in table.to_pyarrow_table(
        columns=["document_id", "manifest_id", "file_name", "page_or_section", "cleaned_text"],
    ).to_pylist():
        edition = by_manifest.get((row["document_id"], row["manifest_id"]))
        if not edition or row["file_name"] != edition.filename:
            continue
        location, text = row["page_or_section"], row["cleaned_text"]
        if not text or not (page := PAGE.fullmatch(location)):
            continue
        rows.append((edition, location, text))
        pages[edition, int(page[1])] = text
    if {edition.document_id for edition, _ in pages} != document_ids:
        raise ValueError("Silver chưa có trang phù hợp cho đủ các nguồn đã chọn.")
    return table.version(), build_index(rows), pages


def snapshot_digest(pages):
    fingerprints = sorted(
        (edition.document_id, edition.version, edition.manifest_id, edition.filename,
         edition.sha256, page, _sha256(text))
        for (edition, page), text in pages.items()
    )
    return _sha256(json.dumps(fingerprints, ensure_ascii=False))


def persist(candidates, *, silver_version, input_sha256):
    checkpoint = (silver_version, input_sha256, EXTRACTOR_REVISION)
    with open_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('yhct_knowledge.batch'))")
        cur.execute("""
            SELECT candidate_count FROM yhct_knowledge.extraction_checkpoint
            WHERE silver_version = %s AND input_sha256 = %s AND extractor_revision = %s
            """, checkpoint)
        previous = cur.fetchone()
        if previous:
            if previous[0] != len(candidates):
                raise ValueError("Số ứng viên thay đổi cho cùng đầu vào và phiên bản extractor.")
            return 0
        inserted = 0
        source_ids = {}
        for candidate in candidates:
            ed = candidate.edition
            source = (ed.document_id, ed.version, ed.manifest_id, candidate.passage_id)
            if source not in source_ids:
                cur.execute("""
                    INSERT INTO yhct_knowledge.source_passage
                        (document_id, version, manifest_id, passage_id, page_or_section,
                         file_sha256, silver_sha256)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (document_id, version, manifest_id, passage_id) DO NOTHING
                    """, (*source, f"trang {candidate.page}", ed.sha256, candidate.silver_sha256))
                cur.execute("""
                    SELECT source_passage_id, page_or_section, file_sha256, silver_sha256
                    FROM yhct_knowledge.source_passage
                    WHERE document_id = %s AND version = %s AND manifest_id = %s AND passage_id = %s
                    """, source)
                source_id, page, file_sha, silver_sha = cur.fetchone()
                if (page, file_sha, silver_sha) != (f"trang {candidate.page}", ed.sha256, candidate.silver_sha256):
                    raise ValueError(f"Bản ghi nguồn không khớp: {source}")
                source_ids[source] = source_id
            cur.execute("""
                INSERT INTO yhct_knowledge.relation_evidence
                    (relation_key, source_passage_id, kind, term_key, term, disease, pattern, formula,
                     heading_page, excerpt, start_offset, end_offset)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (relation_key) DO NOTHING
                """, (candidate.key, source_ids[source], candidate.kind, candidate.term_key, candidate.term,
                      candidate.disease, candidate.pattern, candidate.formula, candidate.heading_page,
                      candidate.excerpt, candidate.start, candidate.end))
            inserted += cur.rowcount
        cur.execute("""
            INSERT INTO yhct_knowledge.extraction_checkpoint
                (silver_version, input_sha256, extractor_revision, candidate_count)
            VALUES (%s, %s, %s, %s)
            """, (*checkpoint, len(candidates)))
        return inserted


def review_relation(relation_id, reviewer, note, *, decision):
    _, _, pages = load_snapshot()
    with open_connection() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT p.document_id, p.version, p.manifest_id, p.passage_id, p.page_or_section,
                   p.file_sha256, p.silver_sha256, r.excerpt, r.start_offset, r.end_offset
            FROM yhct_knowledge.relation_evidence r
            JOIN yhct_knowledge.source_passage p USING (source_passage_id)
            WHERE r.relation_id = %s
            FOR UPDATE OF r
            """, (relation_id,))
        relation = cur.fetchone()
        if not relation:
            raise ValueError(f"Không tìm thấy quan hệ {relation_id}.")
        doc, version, manifest, passage, location, file_sha, silver_sha, excerpt, start, end = relation
        match = PAGE.fullmatch(location)
        if not match:
            raise ValueError("Không xác định được trang PDF.")
        page = int(match[1])
        current = [(ed, text) for (ed, number), text in pages.items() if number == page
                   and (ed.document_id, ed.version, ed.manifest_id, ed.sha256) == (doc, version, manifest, file_sha)]
        if len(current) != 1:
            raise ValueError("Phiên bản hoặc trang cần duyệt không thuộc Silver hiện hành.")
        ed, text = current[0]
        if _sha256(text) != silver_sha or _silver_passage(ed, page, text) != passage or text[start:end] != excerpt:
            raise ValueError("Đoạn Silver đã thay đổi.")
        downloaded = download_to_temp(ed.path)
        try:
            with Path(downloaded).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != file_sha:
                    raise ValueError("PDF gốc không khớp SHA-256.")
        finally:
            cleanup_temp_file(downloaded)
        cur.execute("""
            INSERT INTO yhct_knowledge.review_event (relation_id, reviewer, note, decision)
            VALUES (%s, %s, %s, %s)
            """, (relation_id, reviewer, note, decision))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Write candidate evidence.")
    mode.add_argument("--review", type=int, metavar="RELATION_ID", help="Confirm one reviewed candidate.")
    mode.add_argument("--reject", type=int, metavar="RELATION_ID", help="Reject one reviewed candidate.")
    parser.add_argument("--reviewer")
    parser.add_argument("--note", help="Include the PDF page and reviewed section.")
    parser.add_argument("--silver-version", type=int)
    parser.add_argument("--document-id", action="append", choices=sorted(ACTIVE_DOCUMENTS),
                        help="Limit extraction to selected sources; repeat to choose multiple sources.")
    args = parser.parse_args(argv)
    if args.review is not None or args.reject is not None:
        if args.document_id or args.silver_version is not None:
            parser.error("Lọc nguồn và phiên bản chỉ áp dụng khi trích xuất.")
        if not (args.reviewer and args.reviewer.strip() and args.note and args.note.strip()):
            parser.error("--review/--reject requires --reviewer and --note.")
        relation_id, decision = (args.review, "approve") if args.review is not None else (args.reject, "reject")
        review_relation(relation_id, args.reviewer.strip(), args.note.strip(), decision=decision)
        print(f"relation={relation_id}, decision={decision}")
        return
    silver_version, index, pages = load_snapshot(
        silver_version=args.silver_version, document_ids=args.document_id or ACTIVE_DOCUMENTS,
    )
    candidates = extract_candidates(index, pages)
    counts = dict(sorted(Counter((candidate.edition.document_id, candidate.kind) for candidate in candidates).items()))
    inserted = persist(candidates, silver_version=silver_version, input_sha256=snapshot_digest(pages)) if args.apply else 0
    print(f"silver_version={silver_version}, candidates={len(candidates)}, inserted={inserted}, "
          f"mode={'apply' if args.apply else 'dry_run'}, per_document={counts}")


if __name__ == "__main__":
    main()
