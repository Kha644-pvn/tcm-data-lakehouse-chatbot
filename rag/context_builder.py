import re

from rag.answer_output_guard import fold
from rag.hybrid_service import (
    search_chunks,
)


DEFAULT_CONTEXT_TOP_K = 5


def build_context(
    query_text: str,
    top_k: int = DEFAULT_CONTEXT_TOP_K,
    *,
    document_id=None,
    version=None,
    manifest_id=None,
    passage_id=None,
    document_ids=None,
    method="dense",
    evidence_terms: tuple[str, ...] = (),
):
    """Retrieve evidence and assign labels for answer generation."""
    results = retrieve_context_hits(
        query_text, top_k, method=method, document_id=document_id,
        document_ids=document_ids, version=version, manifest_id=manifest_id,
        passage_id=passage_id, evidence_terms=evidence_terms,
    )
    return pack_context(query_text, method, results)


def retrieve_context_hits(
    query_text: str, top_k: int, *, method: str, document_id=None,
    document_ids=None, version=None, manifest_id=None, passage_id=None,
    evidence_terms: tuple[str, ...] = (),
):
    results = search_chunks(
        method=method,
        query_text=query_text,
        top_k=max(top_k, 8) if evidence_terms else top_k,
        document_id=document_id,
        version=version,
        manifest_id=manifest_id,
        passage_id=passage_id,
        document_ids=document_ids,
    )

    if evidence_terms:
        terms = [fold(term) for term in evidence_terms]

        def evidence_match(result):
            text = fold(result["chunk_text"])
            matches = [bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text)) for term in terms]
            return (matches[0], sum(matches[1:]))

        # Keep the retriever order for equal coverage, including when OCR hid the terms.
        results = sorted(results, key=evidence_match, reverse=True)[:top_k]
        results = [{**result, "rank": rank} for rank, result in enumerate(results, 1)]
    return results


def pack_context(query_text: str, method: str, results: list[dict]) -> dict:
    """Assign current-turn citation labels to ranked passages."""
    if not results:

        return {
            "query":
                query_text,

            "retrieval_method": method,

            "result_count":
                0,

            "context":
                "",

            "sources":
                [],
        }

    context_blocks = []

    sources = []

    for index, result in enumerate(
        results,
        start=1,
    ):

        source_label = (
            f"SOURCE-{index}"
        )

        if result.get("source_kind") == "web":
            context_blocks.append(
                f"[{source_label}]\nPublication: {result['title']} (PMID {result['pmid']})\n"
                f"Source type: Web abstract\nContent:\n{result['chunk_text']}"
            )
            sources.append({
                **{key: result[key] for key in ("source_kind", "chunk_id", "rank", "score", "score_type",
                                                "pmid", "title", "year", "url")},
                "source_label": source_label,
            })
            continue

        block = (
            f"[{source_label}]\n"
            f"Document: "
            f"{result['document_id']}\n"
            f"Version: "
            f"{result['version']}\n"
            f"Page: "
            f"{result['page_or_section']}\n"
            f"Passage ID: "
            f"{result['passage_id']}\n"
            f"Content:\n"
            f"{result['chunk_text']}"
        )

        context_blocks.append(
            block
        )

        sources.append(
            {
                "source_label":
                    source_label,

                "rank":
                    result["rank"],

                "score":
                    result["score"],

                "score_type":
                    result.get("score_type", "cosine_similarity"),

                "chunk_id":
                    result["chunk_id"],

                "passage_id":
                    result["passage_id"],

                "document_id":
                    result["document_id"],

                "version":
                    result["version"],

                "manifest_id":
                    result["manifest_id"],

                "file_name":
                    result["file_name"],

                "page_or_section":
                    result[
                        "page_or_section"
                    ],
            }
        )

    context = "\n\n".join(
        context_blocks
    )

    return {
        "query":
            query_text,

        "retrieval_method": method,

        "result_count":
            len(results),

        "context":
            context,

        "sources":
            sources,
    }
