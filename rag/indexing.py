import uuid

from rag.clients.status_client import (
    mark_rag_indexed,
)

from qdrant_client.models import (
    PointStruct,
)

from rag.clients.handoff_client import (
    get_all_rag_ready_passages,
)

from rag.clients.qdrant_client import (
    get_qdrant_client,
)

from rag.chunking import (
    chunk_passages,
)

from rag.embedding import (
    embed_passages,
)

from rag.qdrant_schema import (
    build_qdrant_payload,
)

from rag.config import (
    QDRANT_COLLECTION_NAME,
    QDRANT_UPSERT_BATCH_SIZE,
)


def build_point_id(
    chunk_id: str,
) -> str:
    """
    Chuyển chunk_id thành UUID deterministic.

    Cùng chunk_id
    => luôn có cùng Qdrant point ID.
    """

    if not chunk_id:

        raise ValueError(
            "chunk_id không được rỗng."
        )

    point_uuid = uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"yhct-rag:{chunk_id}",
    )

    return str(point_uuid)


def build_qdrant_points(
    chunks: list,
):
    """
    Chunk
    → embedding
    → Qdrant PointStruct.
    """

    if not chunks:
        return []

    texts = [
        chunk["chunk_text"]
        for chunk in chunks
    ]

    vectors = embed_passages(
        texts
    )

    if len(vectors) != len(chunks):

        raise RuntimeError(
            "Số vector không khớp "
            "số chunk."
        )

    points = []

    for chunk, vector in zip(
        chunks,
        vectors,
    ):

        payload = (
            build_qdrant_payload(
                chunk
            )
        )

        point_id = build_point_id(
            chunk["chunk_id"]
        )

        point = PointStruct(
            id=point_id,

            vector=vector.tolist(),

            payload=payload,
        )

        points.append(
            point
        )

    return points


def upsert_points(
    points: list,
):
    """
    Upsert Qdrant theo batch.

    Cùng point ID khi chạy lại
    sẽ overwrite point cũ,
    không sinh duplicate.
    """

    if not points:

        return 0

    client = get_qdrant_client()

    total = len(points)

    uploaded = 0

    for start in range(
        0,
        total,
        QDRANT_UPSERT_BATCH_SIZE,
    ):

        end = min(
            start
            + QDRANT_UPSERT_BATCH_SIZE,
            total,
        )

        batch = points[
            start:end
        ]

        client.upsert(
            collection_name=
                QDRANT_COLLECTION_NAME,

            points=batch,

            wait=True,
        )

        uploaded += len(batch)

        print(
            f"Upserted: "
            f"{uploaded}/{total}"
        )

    return uploaded


def index_all_rag_ready():
    """
    Full indexing flow:

    API rag_ready
    → passages
    → chunks
    → embeddings
    → Qdrant.
    """

    print("=" * 70)
    print("LOAD RAG-READY PASSAGES")
    print("=" * 70)

    passages = (
        get_all_rag_ready_passages()
    )

    print(
        "Passages:",
        len(passages),
    )

    if not passages:

        raise RuntimeError(
            "Không có rag_ready passages."
        )

    print()
    print("=" * 70)
    print("CHUNKING")
    print("=" * 70)

    chunks = chunk_passages(
        passages
    )

    print(
        "Chunks:",
        len(chunks),
    )

    if not chunks:

        raise RuntimeError(
            "Không tạo được chunk."
        )

    chunk_ids = [
        chunk["chunk_id"]
        for chunk in chunks
    ]

    if (
        len(chunk_ids)
        != len(set(chunk_ids))
    ):

        raise RuntimeError(
            "Duplicate chunk_id "
            "trước khi indexing."
        )

    print()
    print("=" * 70)
    print("EMBEDDING")
    print("=" * 70)

    points = build_qdrant_points(
        chunks
    )

    print()
    print(
        "Qdrant points:",
        len(points),
    )

    point_ids = [
        str(point.id)
        for point in points
    ]

    if (
        len(point_ids)
        != len(set(point_ids))
    ):

        raise RuntimeError(
            "Duplicate Qdrant point ID."
        )

    print()
    print("=" * 70)
    print("UPSERT QDRANT")
    print("=" * 70)

    uploaded = upsert_points(
        points
    )

    return {
        "passages":
            len(passages),

        "chunks":
            len(chunks),

        "points":
            len(points),

        "upserted":
            uploaded,
    }
def index_single_document(
    document_id: str,
    version: str,
):
    """
    Incremental RAG indexing cho đúng
    một document/version.

    Flow:
        Silver API
        → passages
        → chunks
        → embeddings
        → Qdrant
    """

    from rag.clients.handoff_client import (
        get_silver_passages,
    )

    print("=" * 70)
    print("INCREMENTAL RAG INDEXING")
    print("=" * 70)

    print(
        "Document:",
        document_id,
    )

    print(
        "Version:",
        version,
    )

    # ==========================================================
    # 1. GET SILVER PASSAGES
    # ==========================================================

    result = get_silver_passages(
        document_id=document_id,
        version=version,
    )

    passages = result.get(
        "passages",
        [],
    )

    if not passages:

        raise RuntimeError(
            f"Không có Silver passages cho "
            f"{document_id} {version}."
        )

    # Bổ sung version nếu API passage
    # chưa chứa trực tiếp field này.
    for passage in passages:

        passage["version"] = (
            version
        )

    print(
        "Passages:",
        len(passages),
    )

    # ==========================================================
    # 2. CHUNKING
    # ==========================================================

    chunks = chunk_passages(
        passages
    )

    if not chunks:

        raise RuntimeError(
            "Không tạo được chunk."
        )

    print(
        "Chunks:",
        len(chunks),
    )

    chunk_ids = [
        chunk["chunk_id"]
        for chunk in chunks
    ]

    if (
        len(chunk_ids)
        != len(set(chunk_ids))
    ):

        raise RuntimeError(
            "Duplicate chunk_id."
        )

    # ==========================================================
    # 3. EMBEDDING + POINTS
    # ==========================================================

    points = build_qdrant_points(
        chunks
    )

    print(
        "Points:",
        len(points),
    )

    # ==========================================================
    # 4. UPSERT
    # ==========================================================

    uploaded = upsert_points(
        points
    )

    print(
        "Upserted:",
        uploaded,
    )

    # ==========================================================
    # 5. REPORT BACK TO LAKEHOUSE
    # ==========================================================

    rag_status = mark_rag_indexed(
          document_id=document_id,
          version=version,
          chunk_count=len(chunks),
          point_count=uploaded,
       )

    print(
        "RAG status:",
        rag_status["status"],
    )

    print(
       "Run ID:",
       rag_status["run_id"],
    )

    return {
       "document_id":document_id,
       "version":version,
       "passages":len(passages),
       "chunks":len(chunks),
       "points":len(points),
       "upserted":uploaded,
       "rag_status":rag_status["status"],
       "run_id":rag_status["run_id"],
}