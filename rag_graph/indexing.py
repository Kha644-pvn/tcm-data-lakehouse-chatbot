"""Read the existing Silver handoff and index a new immutable Qdrant collection."""
from urllib.parse import quote

import requests

from rag_graph.chunking import chunks_for_passage
from rag_graph.retrieval import build_collection


def index_silver(client, *, api_url: str, collection: str, documents: list[str],
                 version: str, pages: list[str]) -> int:
    chunks = []
    wanted = set(pages)
    with requests.Session() as http:
        for document in dict.fromkeys(documents):
            response = http.get(
                f"{api_url.rstrip('/')}/sources/{quote(document, safe='')}/silver-passages",
                params={"version": version}, timeout=60,
            )
            response.raise_for_status()
            payload = response.json()
            if (not payload.get("rag_ready") or payload.get("document_id") != document
                    or payload.get("version") != version):
                raise ValueError(f"Silver trả sai phiên bản hoặc {document} chưa sẵn sàng.")
            selected = [
                item for item in payload["passages"] if not wanted or item["page_or_section"] in wanted
            ]
            found = {item["page_or_section"] for item in selected}
            if not selected or wanted - found:
                raise ValueError(f"Không tìm thấy đủ trang đã yêu cầu trong {document}.")
            for item in selected:
                if item["document_id"] != document or item["manifest_id"] != payload["manifest_id"]:
                    raise ValueError("Metadata Silver của passage không khớp tài liệu.")
                chunks.extend(chunks_for_passage(item, version))
    return build_collection(client, collection, chunks)
