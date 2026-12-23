from qdrant_client.models import (
    Filter,
    FieldCondition,
    MatchValue,
)

from qdrant_client.models import MatchAny
from api.services.manifest_service import retired_source_ids

from rag.clients.qdrant_client import (
    get_qdrant_client,
)

from rag.embedding import (
    embed_query,
)

from rag.config import (
    QDRANT_COLLECTION_NAME,
)


DEFAULT_TOP_K = 5


def build_query_filter(
    *,
    document_id=None,
    version=None,
    manifest_id=None,
    passage_id=None,
    document_ids=None,

):
    """
    Tạo Qdrant filter từ metadata.

    Chỉ field nào có giá trị
    mới được thêm vào filter.
    """

    conditions = []
    if document_ids is not None:
         ids = list(dict.fromkeys(document_ids))
         if not ids:  raise ValueError("document_ids không được rỗng")
         conditions.append(FieldCondition(key="document_id",match=MatchAny(any=ids),))


    if document_id:

        conditions.append(
            FieldCondition(
                key="document_id",
                match=MatchValue(
                    value=document_id
                ),
            )
        )

    if version:

        conditions.append(
            FieldCondition(
                key="version",
                match=MatchValue(
                    value=version
                ),
            )
        )

    if manifest_id:

        conditions.append(
            FieldCondition(
                key="manifest_id",
                match=MatchValue(
                    value=manifest_id
                ),
            )
        )

    if passage_id:

        conditions.append(
            FieldCondition(
                key="passage_id",
                match=MatchValue(
                    value=passage_id
                ),
            )
        )

    retired = retired_source_ids()
    return Filter(
        must=conditions or None,
        must_not=[FieldCondition(key="document_id", match=MatchAny(any=list(retired)))] if retired else None,
    )


def semantic_search(
    query_text: str,
    top_k: int = DEFAULT_TOP_K,
    *,
    document_id=None,
    version=None,
    manifest_id=None,
    passage_id=None,
    document_ids=None,
):
    """
    Semantic search có hỗ trợ
    metadata filtering.

    Query
    -> embedding
    -> optional filter
    -> Qdrant
    -> top-k chunks
    """

    query_text = str(
        query_text
    ).strip()

    if not query_text:

        raise ValueError(
            "Query không được rỗng."
        )

    if top_k <= 0:

        raise ValueError(
            "top_k phải > 0."
        )

    # ==========================================
    # 1. EMBED QUERY
    # ==========================================

    query_vector = embed_query(
        query_text
    )

    # ==========================================
    # 2. BUILD FILTER
    # ==========================================

    query_filter = build_query_filter(
        document_id=document_id,
        version=version,
        manifest_id=manifest_id,
        passage_id=passage_id,
        document_ids=document_ids,

    )

    # ==========================================
    # 3. QUERY QDRANT
    # ==========================================

    client = get_qdrant_client()

    response = client.query_points(
        collection_name=
            QDRANT_COLLECTION_NAME,

        query=
            query_vector.tolist(),

        query_filter=
            query_filter,

        limit=
            top_k,

        with_payload=True,

        with_vectors=False,
    )

    # ==========================================
    # 4. NORMALIZE RESULT
    # ==========================================

    results = []

    retired = set(retired_source_ids())
    for point in response.points:

        payload = (
            point.payload
            or {}
        )
        if payload.get("document_id") in retired:
            continue

        results.append(
            {
                "rank":
                    len(results) + 1,

                "score":
                    float(
                        point.score
                    ),

                "point_id":
                    str(
                        point.id
                    ),

                "chunk_id":
                    payload.get(
                        "chunk_id"
                    ),

                "passage_id":
                    payload.get(
                        "passage_id"
                    ),

                "document_id":
                    payload.get(
                        "document_id"
                    ),

                "version":
                    payload.get(
                        "version"
                    ),

                "manifest_id":
                    payload.get(
                        "manifest_id"
                    ),

                "file_name":
                    payload.get(
                        "file_name"
                    ),

                "page_or_section":
                    payload.get(
                        "page_or_section"
                    ),

                "chunk_index":
                    payload.get(
                        "chunk_index"
                    ),

                "chunk_text":
                    payload.get(
                        "chunk_text"
                    ),
            }
        )

    return results
