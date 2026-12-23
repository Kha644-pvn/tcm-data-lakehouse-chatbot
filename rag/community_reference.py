"""Serve reviewed textbook facts bound to the original PDF and Silver passage IDs."""
import logging
import re

from fastapi import HTTPException
from psycopg import Error as DatabaseError

from api.routers.sources import get_silver_passages
from rag import document_transcription


LOG = logging.getLogger(__name__)
PASSAGES = {
    433: "4cf176feaadc3d89b3ed7148", 434: "7592102c1142d5bd3f07dfda",
    436: "0a1b416ee6969cb63c3eb733", 437: "c51fd5e3136d5d983dfdd492",
    438: "a2507ce17806982194329e5d", 439: "165df5fcd1ce83e7f4fb5a62",
    440: "1cd01925d82f70caefe3f6f6", 442: "b5d6d36f7fb879295fe90857",
    443: "a9bc906e061a56304dbda777", 444: "29836cd67c633cb4ed3ff48f",
    445: "73b68de41ec453a41109a963", 446: "d066be837b8e56d1acab1f72",
    447: "1954fcf3a4ccb36785b12296", 448: "0689f6a111831d6ecd22822f",
    449: "0f222488b6d1c595ff59da85", 450: "f7bb3c029b762dc764f826e6",
    451: "d4593da523f9bce008e0c9d1", 452: "fbde31d819f5884ebfb96932",
    453: "ada7170e9fdea561b138b340", 454: "f65e5336a1a3e481519e5d8a",
    455: "eee7f8abaaf785034cd920bf", 456: "3e3157d86a98e9cf692f46ba",
    458: "eac24fc7d8bacb7094f56d96", 459: "d77fb9834e7dcb5dca4f5220",
    460: "fa9435fc2081f593fa1cb810", 461: "deea6d36f5858aa4826770f1",
}


def restore_facet_text(document_id, version, page, passage_id, text, *, medication=False):
    """Apply local image-verified OCR fixes only to the reviewed Silver pages."""
    from rag.community_chapter_data import FACET_OCR, MEDICATION_OCR

    source = document_transcription.PHONG_HAN.source
    if document_id != source.document_id or version != source.version or passage_id != f"PSG-{PASSAGES.get(page)}":
        return text
    changes = MEDICATION_OCR if medication else FACET_OCR
    for misread, checked in changes.get(page, {}).items():
        text = re.sub(rf"\b{re.escape(misread)}\b", checked, text)
    return text


def _verified_pages(pages, *, document_id, document_ids, version, manifest_id, passage_id):
    edition = document_transcription.PHONG_HAN
    ref = edition.source
    expected = {f"trang {page}": f"PSG-{PASSAGES[page]}" for page in pages}
    if (
        (document_id is not None and document_id != ref.document_id)
        or (document_ids is not None and ref.document_id not in document_ids)
        or (version is not None and version != ref.version)
        or (manifest_id is not None and manifest_id != ref.manifest_id)
        or (passage_id is not None and set(expected.values()) != {passage_id})
        or not document_transcription.source_is_current(edition, version)
    ):
        return None
    try:
        data = get_silver_passages(ref.document_id, version=ref.version)
    except (HTTPException, DatabaseError, OSError, RuntimeError):
        LOG.warning("Could not read reviewed textbook passages", exc_info=True)
        return None
    if (
        data.get("version") != ref.version or data.get("manifest_id") != ref.manifest_id
        or data.get("file_name") != edition.filename
    ):
        return None

    checked = {}
    for row in data.get("passages", ()):
        location = row["page_or_section"]
        if (
            location in expected and row["passage_id"] == expected[location]
            and row["document_id"] == ref.document_id and row["manifest_id"] == ref.manifest_id
        ):
            checked[location] = row["passage_id"]
    if checked != expected:
        return None
    return {
        int(location.rsplit(" ", 1)[-1]): {
            "source_label": f"SOURCE-{rank}", "rank": rank, "document_id": ref.document_id,
            "version": ref.version, "manifest_id": ref.manifest_id, "file_name": edition.filename,
            "passage_id": pid, "page_or_section": location,
        }
        for rank, (location, pid) in enumerate(expected.items(), 1)
    }


def answer_chapter(request, **scope):
    from rag.community_chapter_data import REFERENCE

    facts = [fact for topic in request.topics for fact in REFERENCE[topic]]
    sources = _verified_pages(dict.fromkeys(page for page, _ in facts), **scope)
    if not sources:
        return None
    answer = "\n\n".join([
        f"**Theo giáo trình YHCT — {request.topic}**",
        *(f"{paragraph} [{sources[page]['source_label']}]" for page, paragraph in facts),
    ])
    return {
        "status": "answered", "answer": answer, "answer_origin": "reviewed_chapter",
        "sources": list(sources.values()), "citations": [source["source_label"] for source in sources.values()],
        "citation_validation": "reviewed_passages_matched", "result_count": len(sources), "generation_attempts": 0,
        "quality": {"passed": True, "ready_for_llm": False, "issues": []},
    }
