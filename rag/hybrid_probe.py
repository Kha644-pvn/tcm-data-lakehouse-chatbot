"""Read-only benchmark: dense E5 vs. local BM25 vs. RRF fusion.

Runs on the active baseline YHCT documents indexed in Qdrant.
Does not alter Qdrant, Delta tables, PostgreSQL, or existing retrieval modules.

Usage:
    python -m rag.hybrid_probe --cases rag/eval_cases_full_yhct.json
"""
from __future__ import annotations

import argparse
import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

from qdrant_client.models import FieldCondition, Filter, MatchAny

from api.services.manifest_service import baseline_source_ids, retired_source_ids
from rag.clients.qdrant_client import get_qdrant_client
from rag.config import QDRANT_COLLECTION_NAME
from rag.retrieval import semantic_search

REAL_DOCS = baseline_source_ids()
# Small, stable Vietnamese stopword list; do not remove domain nouns such as 'thuoc', 'ho'.
STOPWORDS = set(
    "la gi nhu the nao co nhung cac cua va cho trong bang voi tu mot hai ba "
    "duoc can phai thi khi de hay ve tai sao bao nhieu hay neu nguoi benh".split()
)


def normalize_text(text):
    value = str(text or "").lower().replace("đ", "d")
    value = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def tokenize(text):
    words = [w for w in re.findall(r"[a-z0-9]+", normalize_text(text))
             if len(w) > 1 and w not in STOPWORDS]
    # Vietnamese keywords and phrases can be better represented with adjacent tokens.
    return words + [words[i] + "_" + words[i + 1]
                    for i in range(len(words) - 1)]


def load_real_points():
    client = get_qdrant_client()
    real_filter = Filter(must=[FieldCondition(
        key="document_id", match=MatchAny(any=list(REAL_DOCS))
    )])
    all_points = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=QDRANT_COLLECTION_NAME,
            scroll_filter=real_filter,
            limit=256,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        all_points.extend(points)
        if offset is None:
            break
    if not all_points:
        raise RuntimeError("Qdrant không có point thuộc tập nguồn YHCT đang sử dụng.")
    records = {}
    by_chunk = {}
    by_exact = {}
    for point in all_points:
        payload = dict(point.payload or {})
        if not str(payload.get("chunk_text") or "").strip():
            raise RuntimeError(f"Qdrant point {point.id} thieu chunk_text")
        key = str(point.id)
        records[key] = payload
        if payload.get("chunk_id"):
            by_chunk[str(payload["chunk_id"])] = key
        exact_key = (payload.get("document_id"),
                     payload.get("page_or_section"), payload.get("chunk_text"))
        by_exact[exact_key] = key
    return records, by_chunk, by_exact


class BM25Index:
    def __init__(self, payloads):
        self.keys = list(payloads)
        self.tokens = [tokenize(payloads[key]["chunk_text"]) for key in self.keys]
        self.tfs = [Counter(items) for items in self.tokens]
        self.lengths = [len(items) for items in self.tokens]
        self.avgdl = max(1.0, sum(self.lengths) / max(1, len(self.lengths)))
        self.n = len(self.keys)
        self.df = Counter()
        for tf in self.tfs:
            self.df.update(tf.keys())
        self.k1 = 1.5
        self.b = 0.75

    def search(self, query, limit):
        terms = Counter(tokenize(query))
        scores = []
        for index, tf in enumerate(self.tfs):
            value = 0.0
            norm = self.k1 * (1 - self.b + self.b * self.lengths[index] / self.avgdl)
            for term, count in terms.items():
                frequency = tf.get(term, 0)
                if not frequency:
                    continue
                df = self.df.get(term, 0)
                idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
                value += idf * (frequency * (self.k1 + 1) / (frequency + norm)) * min(count, 2)
            if value > 0:
                scores.append((value, self.keys[index]))
        scores.sort(key=lambda pair: (-pair[0], pair[1]))
        return [key for _, key in scores[:limit]]


def map_dense_results(hits, records, by_chunk, by_exact):
    keys = []
    unresolved = []
    for hit in hits:
        mapped = None
        if hit.get("chunk_id") is not None:
            mapped = by_chunk.get(str(hit["chunk_id"]))
        if mapped is None:
            for possible in ("point_id", "id"):
                if hit.get(possible) is not None and str(hit[possible]) in records:
                    mapped = str(hit[possible])
                    break
        if mapped is None:
            exact_key = (
                hit.get("document_id"), hit.get("page_or_section"),
                hit.get("chunk_text"),
            )
            mapped = by_exact.get(exact_key)
        if mapped is None:
            unresolved.append({k: hit.get(k) for k in
                               ("document_id", "page_or_section", "chunk_id", "passage_id")})
        elif mapped not in keys:
            keys.append(mapped)
    if unresolved:
        raise RuntimeError(
            "Khong map duoc dense result ve Qdrant point. "
            "Vui long gui mau output rag.retrieval.semantic_search: " +
            json.dumps(unresolved[:3], ensure_ascii=False)
        )
    return keys


def rrf_fuse(dense, lexical, rrf_k=60):
    scores = {}
    for ranking in (dense, lexical):
        for index, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (rrf_k + index)
    return [key for key, _ in sorted(scores.items(),
                                    key=lambda row: (-row[1], row[0]))]


def correct_rank(ranking, case, records, top_k=5):
    expected_docs = set(case["expected_document_ids"])
    expected_page = str(case["expected_page"]).strip()
    for rank, key in enumerate(ranking[:top_k], 1):
        item = records[key]
        if (item.get("document_id") in expected_docs and
                str(item.get("page_or_section", "")).strip() == expected_page):
            return rank
    return None


def brief_top(ranking, records, count=5):
    return [{"document_id": records[k].get("document_id"),
             "page_or_section": records[k].get("page_or_section"),
             "chunk_id": records[k].get("chunk_id")}
            for k in ranking[:count]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="rag/eval_cases_full_yhct.json")
    parser.add_argument("--output", default="rag/hybrid_probe_report.json")
    parser.add_argument("--candidate-k", type=int, default=50)
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    if args.candidate_k < args.top_k or args.top_k < 1:
        raise ValueError("candidate-k phai >= top-k >= 1")

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8-sig"))
    retired = set(retired_source_ids())
    cases = [case for case in cases if not retired.intersection(case["expected_document_ids"])]
    if not cases:
        raise ValueError("Bộ đánh giá không còn ca nào có nguồn tham chiếu trong phạm vi.")
    records, by_chunk, by_exact = load_real_points()
    print(f"Qdrant real corpus: {len(records)} chunks")
    lexical = BM25Index(records)
    methods = ("dense", "bm25", "hybrid_rrf")
    measurements = {name: [] for name in methods}
    details = []

    for case in cases:
        dense_raw = semantic_search(
            query_text=case["query"], top_k=args.candidate_k,
            document_ids=list(REAL_DOCS),
        )
        dense = map_dense_results(dense_raw, records, by_chunk, by_exact)
        bm25 = lexical.search(case["query"], args.candidate_k)
        hybrid = rrf_fuse(dense, bm25)
        rankings = {"dense": dense, "bm25": bm25, "hybrid_rrf": hybrid}
        item = {"id": case["id"], "query": case["query"],
                "expected_document_ids": case["expected_document_ids"],
                "expected_page": case["expected_page"]}
        labels = []
        for name in methods:
            rank = correct_rank(rankings[name], case, records, args.top_k)
            measurements[name].append(rank)
            item[name] = {"hit_at_k": rank is not None,
                          "first_correct_rank": rank,
                          "reciprocal_rank": 1 / rank if rank else 0,
                          "top": brief_top(rankings[name], records, args.top_k)}
            labels.append(f"{name}={rank or '-'}")
        print(f"{case['id']}: " + " | ".join(labels))
        details.append(item)

    summary = {}
    for name, ranks in measurements.items():
        n = len(ranks)
        summary[name] = {
            f"hit_at_{args.top_k}": sum(rank is not None for rank in ranks) / n if n else 0.0,
            "mrr": sum(1 / rank for rank in ranks if rank) / n if n else 0.0,
            "hits": sum(rank is not None for rank in ranks),
            "cases": n,
        }
    report = {"corpus": list(REAL_DOCS), "chunks": len(records),
              "top_k": args.top_k, "candidate_k": args.candidate_k,
              "rrf_k": 60, "summary": summary, "cases": details}
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + "=" * 60)
    for name in methods:
        print(f"{name.upper():12} Hit@{args.top_k}={summary[name][f'hit_at_{args.top_k}']:.4f} "
              f"MRR={summary[name]['mrr']:.4f} "
              f"({summary[name]['hits']}/{summary[name]['cases']})")
    print("Saved:", out)
    print("READ-ONLY HYBRID PROBE: COMPLETE")


if __name__ == "__main__":
    main()
