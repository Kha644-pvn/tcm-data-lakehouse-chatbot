"""Build a separate collection, fuse Qdrant dense with BM25, then rerank locally."""
from collections import defaultdict
from math import isfinite
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import models
from sentence_transformers import CrossEncoder

from api.services.manifest_service import retired_source_ids
from rag.config import EMBEDDING_DIMENSION, EMBEDDING_MODEL_NAME
from rag.embedding import embed_passages, embed_query
from rag.hybrid_probe import BM25Index

DEFAULT_COLLECTION = "yhct_graph_v1"
DEFAULT_RERANKER = "BAAI/bge-reranker-v2-m3"
INDEX_FORMAT = "silver_semantic_v1"
PASSAGE_CONTEXT_CHARS = 1800


def passage_key(item: dict) -> tuple[str, str, str]:
    return item["document_id"], item["version"], item["passage_id"]


def adjacent_context(item: dict, group: list[dict], limit: int = PASSAGE_CONTEXT_CHARS) -> str:
    center = next(index for index, entry in enumerate(group) if entry["chunk_id"] == item["chunk_id"])
    lower, upper = center, center + 1
    used = len(item["chunk_text"])
    while lower > 0 or upper < len(group):
        previous = len(group[lower - 1]["chunk_text"]) + 2 if lower > 0 else limit + 1
        following = len(group[upper]["chunk_text"]) + 2 if upper < len(group) else limit + 1
        if used + min(previous, following) > limit:
            break
        if previous <= following:
            lower -= 1
            used += previous
        else:
            upper += 1
            used += following
    return "\n\n".join(entry["chunk_text"] for entry in group[lower:upper])


def reciprocal_rank(*lists: list[str], k: int = 60) -> list[str]:
    scores = defaultdict(float)
    for items in lists:
        for rank, key in enumerate(dict.fromkeys(items), 1):
            scores[key] += 1 / (k + rank)
    return sorted(scores, key=lambda key: -scores[key])


def build_collection(client, name: str, chunks: list[dict]) -> int:
    if not name.startswith("yhct_graph_"):
        raise ValueError("Tên collection mới phải bắt đầu bằng yhct_graph_.")
    if not chunks:
        raise ValueError("Không có đoạn Silver để lập chỉ mục.")
    retired = set(retired_source_ids())
    if any(item["document_id"] in retired for item in chunks):
        raise ValueError("Collection mới chứa nguồn đã được rút khỏi tập tài liệu.")
    unique = {item["chunk_id"]: item for item in chunks}
    chunks = list(unique.values())
    if client.collection_exists(name):
        raise ValueError(f"Collection {name} đã tồn tại. Hãy chọn tên revision mới.")

    client.create_collection(name, vectors_config=models.VectorParams(
        size=EMBEDDING_DIMENSION, distance=models.Distance.COSINE,
    ))
    for start in range(0, len(chunks), 32):
        batch = chunks[start:start + 32]
        vectors = embed_passages([item["chunk_text"] for item in batch])
        client.upsert(name, points=[
            models.PointStruct(id=str(uuid5(NAMESPACE_URL, item["chunk_id"])), vector=vector.tolist(), payload=item)
            for item, vector in zip(batch, vectors, strict=True)
        ], wait=True)
    # Publish only after all writes complete. Readers reject partial builds.
    client.upsert(name, points=[models.PointStruct(
        id=str(uuid5(NAMESPACE_URL, name + "/catalog")), vector=[1.0] + [0.0] * (EMBEDDING_DIMENSION - 1),
        payload={"kind": "catalog", "embedding": EMBEDDING_MODEL_NAME, "format": INDEX_FORMAT, "size": len(chunks)},
    )], wait=True)
    return len(chunks)


class HybridRetriever:
    def __init__(self, client, collection: str, *, reranker: str = DEFAULT_RERANKER,
                 top_k: int = 4, candidates: int = 16, device: str = "cpu"):
        if not 3 <= top_k <= 5 or not top_k <= candidates <= 50:
            raise ValueError("Cần 3 <= top_k <= 5 và top_k <= candidates <= 50.")
        self.client = client
        self.collection = collection
        self.top_k = top_k
        self.candidates = candidates
        self.reranker_name = reranker
        self.device = device
        self._ranker = None
        self._retired_ids = retired_source_ids()
        self._records, self._lexical = self._load()
        self._passages = defaultdict(list)
        for item in self._records.values():
            self._passages[passage_key(item)].append(item)
        for group in self._passages.values():
            group.sort(key=lambda item: item.get("chunk_index", 0))

    def _load(self):
        if not self.client.collection_exists(self.collection):
            raise ValueError(f"Chưa có collection {self.collection}. Chạy lệnh index trước.")
        records, catalog, offset = {}, None, None
        while True:
            points, offset = self.client.scroll(self.collection, offset=offset, limit=256, with_payload=True)
            for point in points:
                payload = point.payload or {}
                if payload.get("kind") == "catalog":
                    catalog = payload
                elif payload.get("kind") == "chunk":
                    records[str(point.id)] = payload
            if offset is None:
                break
        if (not catalog or catalog["embedding"] != EMBEDDING_MODEL_NAME or catalog["format"] != INDEX_FORMAT
                or catalog["size"] != len(records)):
            raise ValueError("Collection chưa lập chỉ mục xong hoặc cấu hình embedding không khớp.")
        records = {key: value for key, value in records.items() if value["document_id"] not in self._retired_ids}
        return records, BM25Index(records)

    def search(self, query: str) -> list[dict]:
        if not self._records:
            return []
        dense = self.client.query_points(
            self.collection, query=embed_query(query).tolist(), limit=self.candidates,
            query_filter=models.Filter(
                must=[models.FieldCondition(key="kind", match=models.MatchValue(value="chunk"))],
                must_not=[models.FieldCondition(
                    key="document_id", match=models.MatchAny(any=list(self._retired_ids)),
                )] if self._retired_ids else None,
            ),
            with_payload=False,
        ).points
        keyword = self._lexical.search(query, self.candidates)
        ranked = reciprocal_rank([str(p.id) for p in dense], keyword)[:self.candidates]
        selected = [self._records[key] for key in ranked if key in self._records]
        if not selected:
            return []
        if self._ranker is None:
            self._ranker = CrossEncoder(self.reranker_name, device=self.device, max_length=768, trust_remote_code=False)
        values = self._ranker.predict([(query, item["chunk_text"]) for item in selected],
                                      batch_size=4, show_progress_bar=False)
        rescored = sorted(zip(selected, map(float, values), strict=True), key=lambda pair: -pair[1])
        output, seen = [], set()
        for item, score in rescored:
            identity = passage_key(item)
            if not isfinite(score) or identity in seen:
                continue
            seen.add(identity)
            text = adjacent_context(item, self._passages[identity])
            output.append({**item, "chunk_text": text, "score": score, "rank": len(output) + 1,
                           "score_type": "cross_encoder_score"})
            if len(output) >= self.top_k:
                break
        return output
