"""Production-facing dispatcher: Dense (backwards compatible) or read-only Hybrid.

Hybrid V2 matches the evaluated local BM25 + weighted RRF configuration:
- Dense candidates: Qdrant cosine search, 50
- Lexical candidates: local BM25 on the active YHCT baseline, 50
- RRF weights: dense=1, BM25=2, k=60
- one result per (document_id, version, page_or_section)

Data source for lexical index is a snapshot of existing Qdrant payloads; restart
FastAPI after a corpus reindex/append so the in-memory cache is rebuilt.
No writes to Delta, Qdrant or PostgreSQL are performed by this module.
"""
from __future__ import annotations

import math
from collections import Counter
from functools import lru_cache
from threading import Lock
from typing import Optional, Sequence

from rag.hybrid_probe import (
    REAL_DOCS,
    BM25Index,
    load_real_points,
    map_dense_results,
    tokenize,
)
from rag.retrieval import semantic_search

CANDIDATE_K = 50
RRF_K = 60
DENSE_WEIGHT = 1.0
BM25_WEIGHT = 2.0
_corpus_lock = Lock()


@lru_cache(maxsize=1)
def _load_corpus():
    """Lazy, once-per-process snapshot of real YHCT payloads and BM25 index."""
    records, by_chunk, by_exact = load_real_points()
    return records, by_chunk, by_exact, BM25Index(records)


def _get_corpus():
    with _corpus_lock:
        return _load_corpus()


def clear_hybrid_cache():
    """Call after reindexing if the API process is not restarted."""
    with _corpus_lock:
        _load_corpus.cache_clear()


def _validate_scope(*, document_id, document_ids):
    corpus_ids = set(REAL_DOCS)
    if document_id is not None and document_id not in corpus_ids:
        raise ValueError(
            f"Hybrid chỉ hỗ trợ tập nguồn YHCT đang sử dụng; document_id={document_id!r}. "
            "Hãy dùng method='dense' cho tài liệu ngoài corpus thật."
        )
    if document_ids is None:
        chosen = corpus_ids
    else:
        if isinstance(document_ids, str):
            raise ValueError("document_ids phải là danh sách chuỗi, không phải một chuỗi.")
        chosen = set(document_ids)
        if not chosen:
            raise ValueError("document_ids không được rỗng.")
        unsupported = chosen - corpus_ids
        if unsupported:
            raise ValueError(
                "Hybrid chỉ hỗ trợ tập nguồn YHCT đang sử dụng. IDs ngoài phạm vi: "
                + ", ".join(sorted(unsupported))
            )
    if document_id is not None:
        chosen &= {document_id}
    return chosen


def _eligible_records(records, document_ids, version, manifest_id, passage_id):
    return {
        key for key, p in records.items()
        if p.get("document_id") in document_ids
        and (version is None or p.get("version") == version)
        and (manifest_id is None or p.get("manifest_id") == manifest_id)
        and (passage_id is None or p.get("passage_id") == passage_id)
    }


def _bm25_filtered(lexical: BM25Index, query: str, limit: int, allowed_keys: set[str]):
    # For unfiltered real corpus, reuse precisely the search used by V1 benchmark.
    if len(allowed_keys) == lexical.n:
        return lexical.search(query, limit)

    counts = Counter(tokenize(query))
    if not counts:
        return []
    scores = []
    for index, key in enumerate(lexical.keys):
        if key not in allowed_keys:
            continue
        tf = lexical.tfs[index]
        norm = lexical.k1 * (
            1 - lexical.b + lexical.b * lexical.lengths[index] / lexical.avgdl
        )
        score = 0.0
        for term, query_count in counts.items():
            frequency = tf.get(term, 0)
            if not frequency:
                continue
            df = lexical.df.get(term, 0)
            idf = math.log(1 + (lexical.n - df + 0.5) / (df + 0.5))
            score += (
                idf * frequency * (lexical.k1 + 1) / (frequency + norm)
                * min(query_count, 2)
            )
        if score > 0:
            scores.append((score, key))
    scores.sort(key=lambda pair: (-pair[0], pair[1]))
    return [key for _, key in scores[:limit]]


def _weighted_rrf(dense: list[str], bm25: list[str]):
    fused: dict[str, float] = {}
    for ranking, weight in (
        (dense, DENSE_WEIGHT),
        (bm25, BM25_WEIGHT),
    ):
        for position, key in enumerate(ranking, 1):
            fused[key] = fused.get(key, 0.0) + weight / (RRF_K + position)
    return fused


def hybrid_search(
    query_text: str,
    top_k: int = 5,
    *,
    document_id: Optional[str] = None,
    version: Optional[str] = None,
    manifest_id: Optional[str] = None,
    passage_id: Optional[str] = None,
    document_ids: Optional[Sequence[str]] = None,
    candidate_k: int = CANDIDATE_K,
):
    query_text = str(query_text).strip()
    if not query_text:
        raise ValueError("Query không được rỗng.")
    if not isinstance(top_k, int) or top_k <= 0:
        raise ValueError("top_k phải > 0.")
    if not isinstance(candidate_k, int) or candidate_k < top_k:
        raise ValueError("candidate_k phải >= top_k.")

    chosen_docs = _validate_scope(document_id=document_id, document_ids=document_ids)
    if not chosen_docs:
        return []

    records, by_chunk, by_exact, lexical = _get_corpus()
    allowed_keys = _eligible_records(
        records, chosen_docs, version, manifest_id, passage_id
    )
    if not allowed_keys:
        return []

    dense_hits = semantic_search(
        query_text=query_text,
        top_k=candidate_k,
        document_ids=sorted(chosen_docs),
        version=version,
        manifest_id=manifest_id,
        passage_id=passage_id,
    )
    try:
        dense = map_dense_results(dense_hits, records, by_chunk, by_exact)
    except RuntimeError as exc:
        raise RuntimeError(
            "Dense result không thuộc snapshot Hybrid hiện tại. "
            "Khởi động lại FastAPI sau khi index dữ liệu mới."
        ) from exc

    # Safety: even if upstream Qdrant filter behavior changes, never leak out-of-scope hits.
    dense = [key for key in dense if key in allowed_keys]
    bm25 = _bm25_filtered(lexical, query_text, candidate_k, allowed_keys)
    scores = _weighted_rrf(dense, bm25)

    ranked = sorted(scores, key=lambda key: (-scores[key], key))
    dense_ranks = {key: index for index, key in enumerate(dense, 1)}
    bm25_ranks = {key: index for index, key in enumerate(bm25, 1)}

    results = []
    seen_pages = set()
    for key in ranked:
        p = records[key]
        page_key = (p.get("document_id"), p.get("version"), p.get("page_or_section"))
        if page_key in seen_pages:
            continue
        seen_pages.add(page_key)
        results.append({
            "rank": len(results) + 1,
            "score": float(scores[key]),
            "score_type": "rrf",
            "retrieval_method": "hybrid",
            "point_id": key,
            "chunk_id": p.get("chunk_id"),
            "passage_id": p.get("passage_id"),
            "document_id": p.get("document_id"),
            "version": p.get("version"),
            "manifest_id": p.get("manifest_id"),
            "file_name": p.get("file_name"),
            "page_or_section": p.get("page_or_section"),
            "chunk_index": p.get("chunk_index"),
            "chunk_text": p.get("chunk_text"),
            "dense_rank": dense_ranks.get(key),
            "bm25_rank": bm25_ranks.get(key),
        })
        if len(results) >= top_k:
            break
    return results


def search_chunks(
    query_text: str,
    top_k: int = 5,
    *,
    method: str = "dense",
    document_id=None,
    version=None,
    manifest_id=None,
    passage_id=None,
    document_ids=None,
):
    """Single entry-point for both /rag/search and /rag/context."""
    if method == "dense":
        hits = semantic_search(
            query_text=query_text,
            top_k=top_k,
            document_id=document_id,
            version=version,
            manifest_id=manifest_id,
            passage_id=passage_id,
            document_ids=document_ids,
        )
        return [
            {**hit, "score_type": "cosine_similarity", "retrieval_method": "dense"}
            for hit in hits
        ]
    if method == "hybrid":
        return hybrid_search(
            query_text=query_text,
            top_k=top_k,
            document_id=document_id,
            version=version,
            manifest_id=manifest_id,
            passage_id=passage_id,
            document_ids=document_ids,
        )
    raise ValueError("method chỉ hỗ trợ 'dense' hoặc 'hybrid'.")
