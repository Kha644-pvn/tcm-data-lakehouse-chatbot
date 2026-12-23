"""Bind an explicit PDF page request to the registered Silver passage and PDF."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

from deltalake.exceptions import DeltaError
from fastapi import HTTPException
from minio.error import S3Error
import psycopg
import pymupdf
from urllib3.exceptions import HTTPError

from api.routers.sources import get_passage_traceability, get_silver_passages
from api.services.minio_service import cleanup_temp_file, download_to_temp
from rag.answer_output_guard import fold
from rag.conversation import SOURCE_LABEL, SourceReference
from rag.section_question import DOC_ID, QUERY_PAGE, QUERY_VERSION


PAGE_INTENT = re.compile(
    r"\b(?:(?:trich|chep|doc|xem) (?:nguyen van|van ban|noi dung)"
    r"|(?:viet|ghi|noi|trinh bay) (?:gi|nhu the nao)|noi dung(?: nguyen van)? (?:o |cua )?trang)\b"
)
PAGE_REFERENCE = re.compile(
    r"\b(?:trang|nguon|tai lieu|giao trinh|doan trich) (?:do|nay|vua (?:dan|neu|trich))\b"
)
PRINTED_PAGE = re.compile(r"\btrang in(?:\s+\d+)?\b")


@dataclass(frozen=True)
class PageRequest:
    document_id: str | None
    page: int | None
    version: str | None
    source: SourceReference | None
    problem: str | None = None


def page_request(question: str, *, source: SourceReference | None = None) -> PageRequest | None:
    text = fold(question)
    pages = {int(page) for page in QUERY_PAGE.findall(text)}
    labels = {f"SOURCE-{int(label)}" for label in SOURCE_LABEL.findall(text)}
    refers_to_source = bool(labels or PAGE_REFERENCE.search(text))
    printed_page = bool(PRINTED_PAGE.search(text))
    if not PAGE_INTENT.search(text) or not (pages or refers_to_source or printed_page):
        return None

    documents = {doc.upper() for doc in DOC_ID.findall(text)}
    versions = set(QUERY_VERSION.findall(text))
    problem = None
    if printed_page:
        problem = "Bạn muốn xem trang số mấy theo số thứ tự của tệp PDF? Số trang in có thể khác."
    elif any(len(options) > 1 for options in (pages, documents, versions, labels)) or 0 in pages:
        problem = "Hãy chọn đúng một tài liệu, phiên bản và số trang PDF để đối chiếu."
    elif labels and (not source or source.source_label not in labels):
        problem = "Bạn muốn xem trang PDF thuộc trích dẫn nào? Hãy chọn nguồn hoặc nêu mã tài liệu và trang."

    return PageRequest(
        document_id=next(iter(documents), None),
        page=next(iter(pages), None),
        version=next(iter(versions), None),
        source=source if refers_to_source else None,
        problem=problem,
    )


def _response(status, answer):
    return {"status": status, "answer": answer, "sources": [], "citations": [], "result_count": 0}


def _conflict(values):
    return len({str(value).casefold() for value in values if value is not None}) > 1


def _pdf_text(trace, page):
    pdf_file = download_to_temp(trace["storage"]["storage_path"])
    try:
        with Path(pdf_file).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != trace["integrity"]["file_hash_sha256"].lower():
            raise ValueError("Registered PDF hash does not match")
        with pymupdf.open(pdf_file) as pdf:
            return pdf[page - 1].get_text().strip()
    finally:
        cleanup_temp_file(pdf_file)


def answer_page(
    request: PageRequest, *, document_id=None, document_ids=None, version=None,
    manifest_id=None, passage_id=None,
):
    if request.problem:
        return _response("needs_clarification", request.problem)

    source = request.source
    filters = {key.upper() for key in document_ids} if document_ids is not None else None
    versions = (request.version, version, source.version if source else None)
    documents = (request.document_id, document_id, source.document_id if source else None)
    if _conflict(documents) or _conflict(versions):
        return _response("insufficient_context", "Tài liệu hoặc phiên bản được hỏi nằm ngoài phạm vi đã chọn.")
    selected_document = next((item.upper() for item in documents if item), None)
    selected_version = next((item for item in versions if item), None)
    if selected_document is None and filters and len(filters) == 1:
        selected_document = next(iter(filters))
    if selected_document and filters is not None and selected_document not in filters:
        return _response("insufficient_context", "Tài liệu được hỏi nằm ngoài phạm vi đã chọn.")

    reference_pages = QUERY_PAGE.findall(fold(source.page_or_section)) if source else []
    source_page = int(reference_pages[0]) if len(reference_pages) == 1 else None
    if source_page and request.page and source_page != request.page:
        return _response("insufficient_context", "Số trang được hỏi khác với trang của trích dẫn đã chọn.")
    page = request.page or source_page
    if selected_document is None or not page:
        return _response("needs_clarification", "Bạn muốn xem trang PDF số mấy của tài liệu nào? Hãy nêu mã như SRC-05.")

    try:
        silver = get_silver_passages(selected_document, version=selected_version)
        selected_version = silver["version"]
        if _conflict((silver["manifest_id"], manifest_id, source.manifest_id if source else None)):
            return _response("insufficient_context", "Manifest của trang PDF khác với phạm vi đã chọn.")
        page_label = f"trang {page}"
        matching = {
            item["passage_id"].casefold(): item for item in silver["passages"]
            if fold(item["page_or_section"]) == page_label
            and item["file_name"] == silver["file_name"]
        }
        if len(matching) != 1:
            return _response("insufficient_context", "Không xác định được duy nhất đoạn Silver cho trang PDF này.")
        item = next(iter(matching.values()))
        if _conflict((item["passage_id"], passage_id, source.passage_id if source else None)):
            return _response("insufficient_context", "Đoạn Silver của trang PDF khác với trích dẫn đã chọn.")

        trace = get_passage_traceability(selected_document, item["passage_id"], version=selected_version)
        keys = ("document_id", "manifest_id", "page_or_section", "cleaned_text")
        if (any(trace["passage"][key] != item[key] for key in keys)
                or trace["passage"]["passage_id"].casefold() != item["passage_id"].casefold()
                or trace["passage"]["version"] != selected_version
                or trace["source"]["file_name"] != item["file_name"]):
            return _response("insufficient_context", "Không đối chiếu được đoạn Silver với hồ sơ nguồn của trang PDF.")
        native = _pdf_text(trace, page)
    except (HTTPException, DeltaError, psycopg.Error, S3Error, HTTPError, OSError, RuntimeError, ValueError, IndexError):
        return _response("insufficient_context", "Chưa kiểm tra được trang PDF và dấu vết nguồn trong phạm vi yêu cầu.")

    body = native or item["cleaned_text"].strip()
    if not body:
        return _response("insufficient_context", "Trang đã xác định không có văn bản trích xuất được.")
    heading = (
        "Văn bản lấy từ lớp chữ của PDF gốc đã đối chiếu mã SHA-256."
        if native else "Văn bản từ Silver. Trang PDF đã đối chiếu không có lớp chữ trích xuất được."
    )
    label = "SOURCE-1"
    quote = "\n".join(f"> {line}" for line in body.splitlines())
    return {
        "status": "answered",
        "answer": f"**{selected_document} · {selected_version} · trang PDF {page}.** {heading} [{label}]\n\n{quote}",
        "answer_origin": "exact_pdf_page" if native else "silver_page",
        "sources": [{
            "source_label": label,
            **{key: item[key] for key in ("document_id", "manifest_id", "file_name", "page_or_section", "passage_id")},
            "version": selected_version,
        }],
        "citations": [label],
        "result_count": 1,
        "citation_validation": "pdf_page_hash_matched" if native else "silver_page_matched",
        "generation_attempts": 0,
        "quality": {"passed": True, "ready_for_llm": False, "issues": []},
    }
